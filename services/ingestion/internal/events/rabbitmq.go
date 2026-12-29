// Package events provides the RabbitMQ event-bus boundary for ingestion service.
//
// In Ingestion service, confirmed object uploads in MinIO/S3 are translated into durable
// asynchronous work for downstream Python Temporal workers via this package. It
// isolates AMQP connection management, topology guardrails, publisher confirms, and
// error translation behind the EventPublisher interface so HTTP handlers and unit
// tests remain decoupled from broker driver internals.
//
// Core responsibilities include:
//   - Connection & Channel Lifecycle: Managing AMQP dial configuration, heartbeats,
//     bounded reconnect backoff, and synchronized graceful shutdown.
//   - Topology Guardrails: Idempotently declaring or passively verifying the target
//     exchange, durable work queue, bindings, and dead-letter exchange (DLX) routing.
//   - Publisher Confirms & Delivery Guarantees: Enforcing mandatory routing and
//     waiting synchronously for broker ACKs/NACKs before reporting ingestion success.
//   - Contract Serialization: Marshaling invoice.ingested payloads aligned with
//     shared/contracts/invoice_ingested.schema.json alongside persistent delivery and
//     correlation headers.
//   - Error Classification & Readiness: Translating connection drops, NACKs, and
//     unroutable returns into typed sentinel errors (ErrBrokerUnavailable,
//     ErrPublishRejected, ErrInvalidPayload) and exposing Ping for /readyz.
//
// Object storage operations (MinIO/S3), PostgreSQL state transitions, and PDF/ERP
// reconciliation logic are intentionally excluded from this package to preserve clean
// separation between byte durability and workflow orchestration.
package events

import (
	"context"
	"encoding/json"
	"fmt"
	"sync"
	"time"

	amqp "github.com/rabbitmq/amqp091-go"
)

// rabbitPublisher implements EventPublisher using RabbitMQ as the broker.
type rabbitPublisher struct {
	cfg RabbitMQConfig // configuration for RabbitMQ connection and publishing

	mu        sync.Mutex       // protects conn, ch, returnsCh, closed
	conn      *amqp.Connection // AMQP connection
	ch        *amqp.Channel    // AMQP channel
	returnsCh chan amqp.Return // channel for returned messages
	closed    bool             // indicates if the publisher is closed
}

func NewRabbitPublisher(cfg RabbitMQConfig) (EventPublisher, error) {
	if cfg.Heartbeat == 0 {
		cfg.Heartbeat = 10 * time.Second
	}
	if cfg.DialTimeout == 0 {
		cfg.DialTimeout = 5 * time.Second
	}
	if cfg.PublishTimeout == 0 {
		cfg.PublishTimeout = 5 * time.Second
	}
	if cfg.RoutingKey == "" {
		cfg.RoutingKey = EventInvoiceIngested
	}

	p := &rabbitPublisher{cfg: cfg}
	if err := p.connect(); err != nil {
		return nil, err
	}
	return p, nil
}

// connect establishes a connection to RabbitMQ, opens a channel,
// ensures the exchange and queue topology, and enables publisher confirms.
func (p *rabbitPublisher) connect() error {
	ampqCfg := amqp.Config{
		Heartbeat:       p.cfg.Heartbeat,
		Dial:            amqp.DefaultDial(p.cfg.DialTimeout),
		TLSClientConfig: p.cfg.TLSConfig,
	}

	conn, err := amqp.DialConfig(p.cfg.URI, ampqCfg)
	if err != nil {
		return fmt.Errorf("%w: dial failed: %v", ErrBrokerUnavailable, err)
	}

	ch, err := conn.Channel()
	if err != nil {
		_ = conn.Close()
		return fmt.Errorf("%w: open channel failed: %v", ErrBrokerUnavailable, err)
	}

	if err := p.ensureTopology(ch); err != nil {
		_ = ch.Close()
		_ = conn.Close()
		return err
	}

	// Put channel into publisher-confirm mode
	if err := ch.Confirm(false); err != nil {
		_ = ch.Close()
		_ = conn.Close()
		return fmt.Errorf("%w: enable confirm mode: %v", ErrBrokerUnavailable, err)
	}

	returns := ch.NotifyReturn(make(chan amqp.Return, 16))

	p.conn = conn
	p.ch = ch
	p.returnsCh = returns
	return nil
}

// ensureTopology declares the exchanges, queues, and bindings
// required for invoice event publishing and dead-letter handling.
func (p *rabbitPublisher) ensureTopology(ch *amqp.Channel) error {
	// If topology management is disabled, only verify
	// that the main exchange already exists.
	if !p.cfg.DeclareTopology {
		if err := ch.ExchangeDeclarePassive(
			p.cfg.Exchange,
			"topic",
			true,
			false,
			false,
			false,
			nil,
		); err != nil {
			return fmt.Errorf(
				"%w: exchange check failed: %v",
				ErrBrokerUnavailable,
				err,
			)
		}

		return nil
	}

	// Declare main topic exchange.
	if err := ch.ExchangeDeclare(
		p.cfg.Exchange,
		"topic",
		true,
		false,
		false,
		false,
		nil,
	); err != nil {
		return fmt.Errorf(
			"%w: declare exchange: %v",
			ErrBrokerUnavailable,
			err,
		)
	}

	// Declare dead-letter topology when configured.
	if p.cfg.DLXExchange != "" {
		if p.cfg.DLQQueue == "" || p.cfg.DLQRoutingKey == "" {
			return fmt.Errorf(
				"%w: DLQ queue and routing key are required",
				ErrInvalidPayload,
			)
		}

		// Declare dead-letter exchange.
		if err := ch.ExchangeDeclare(
			p.cfg.DLXExchange,
			"direct",
			true,
			false,
			false,
			false,
			nil,
		); err != nil {
			return fmt.Errorf(
				"%w: declare dlx: %v",
				ErrBrokerUnavailable,
				err,
			)
		}

		// Declare dead-letter queue.
		if _, err := ch.QueueDeclare(
			p.cfg.DLQQueue,
			true,
			false,
			false,
			false,
			nil,
		); err != nil {
			return fmt.Errorf(
				"%w: declare dlq: %v",
				ErrBrokerUnavailable,
				err,
			)
		}

		// Bind DLQ to dead-letter exchange.
		if err := ch.QueueBind(
			p.cfg.DLQQueue,
			p.cfg.DLQRoutingKey,
			p.cfg.DLXExchange,
			false,
			nil,
		); err != nil {
			return fmt.Errorf(
				"%w: bind dlq: %v",
				ErrBrokerUnavailable,
				err,
			)
		}
	}

	// Declare main processing queue.
	if p.cfg.Queue != "" {
		args := amqp.Table{}

		if p.cfg.DLXExchange != "" {
			args["x-dead-letter-exchange"] = p.cfg.DLXExchange
			args["x-dead-letter-routing-key"] = p.cfg.DLQRoutingKey
		}

		q, err := ch.QueueDeclare(
			p.cfg.Queue,
			true,  // durable
			false, // auto-delete
			false, // exclusive
			false, // no-wait
			args,
		)
		if err != nil {
			return fmt.Errorf(
				"%w: declare queue: %v",
				ErrBrokerUnavailable,
				err,
			)
		}

		// Bind main queue to main exchange.
		if err := ch.QueueBind(
			q.Name,
			p.cfg.RoutingKey,
			p.cfg.Exchange,
			false,
			nil,
		); err != nil {
			return fmt.Errorf(
				"%w: bind queue: %v",
				ErrBrokerUnavailable,
				err,
			)
		}
	}

	return nil
}

// PublishInvoiceIngested publishes an InvoiceIngestedEvent to RabbitMQ with mandatory routing.
func (p *rabbitPublisher) PublishInvoiceIngested(ctx context.Context, evt InvoiceIngestedEvent) error {
	if evt.AuditRunID == "" || evt.S3Bucket == "" || evt.S3Key == "" || evt.FileSHA256 == "" {
		return fmt.Errorf("%w: missing required lineage fields", ErrInvalidPayload)
	}
	if evt.SchemaVersion == "" {
		evt.SchemaVersion = SchemaVersion
	}
	if evt.EventID == "" {
		evt.EventID = evt.AuditRunID // Deterministic idempotency key for downstream consumers
	}
	if evt.IngestedAt.IsZero() {
		evt.IngestedAt = time.Now().UTC()
	}

	body, err := json.Marshal(evt)
	if err != nil {
		return fmt.Errorf("%w: json marshal: %v", ErrInvalidPayload, err)
	}

	pubCtx, cancel := context.WithTimeout(ctx, p.cfg.PublishTimeout)
	defer cancel()

	p.mu.Lock()
	defer p.mu.Unlock()

	if p.closed {
		return fmt.Errorf("%w: publisher is closed", ErrBrokerUnavailable)
	}

	if err := p.ensureConnectedWithBackoff(pubCtx); err != nil {
		return err
	}

	// Drain any stale unroutable return notices before publishing
	select {
	case <-p.returnsCh:
	default:
	}

	msg := amqp.Publishing{
		DeliveryMode:    amqp.Persistent,
		ContentType:     "application/json",
		ContentEncoding: "utf-8",
		MessageId:       evt.EventID,
		CorrelationId:   evt.AuditRunID,
		Timestamp:       evt.IngestedAt.UTC(),
		Type:            EventInvoiceIngested,
		Headers: amqp.Table{
			"x-schema-version": evt.SchemaVersion,
			"x-audit-run-id":   evt.AuditRunID,
			"x-source-type":    evt.SourceType,
		},
		Body: body,
	}

	// mandatory=true ensures RabbitMQ returns the message if no queue matches the routing key
	deferred, err := p.ch.PublishWithDeferredConfirmWithContext(
		pubCtx,
		p.cfg.Exchange,
		p.cfg.RoutingKey,
		true,  // mandatory
		false, // immediate
		msg,
	)
	if err != nil {
		p.resetLocked()
		return fmt.Errorf("%w: publish failed: %v", ErrBrokerUnavailable, err)
	}

	// Check if RabbitMQ immediately returned the message as unroutable
	select {
	case ret := <-p.returnsCh:
		return fmt.Errorf("%w: unroutable message (code %d: %s)", ErrPublishRejected, ret.ReplyCode, ret.ReplyText)
	default:
	}

	acked, err := deferred.WaitContext(pubCtx)
	if err != nil {
		p.resetLocked()
		return fmt.Errorf("%w: confirm wait failed: %v", ErrBrokerUnavailable, err)
	}
	if !acked {
		return fmt.Errorf("%w: broker NACKed message for audit_run_id=%s", ErrPublishRejected, evt.AuditRunID)
	}

	// Final check for async basic.return arriving right before ACK
	select {
	case ret := <-p.returnsCh:
		return fmt.Errorf("%w: unroutable message (code %d: %s)", ErrPublishRejected, ret.ReplyCode, ret.ReplyText)
	default:
		return nil
	}
}

// ensureConnectedWithBackoff checks if the publisher is connected to RabbitMQ,
// and if not, attempts to reconnect with exponential backoff.
func (p *rabbitPublisher) ensureConnectedWithBackoff(ctx context.Context) error {
	if p.conn != nil && !p.conn.IsClosed() && p.ch != nil && !p.ch.IsClosed() {
		return nil
	}
	p.resetLocked()

	backoff := 100 * time.Millisecond
	var lastErr error
	for attempt := 0; attempt < 3; attempt++ {
		if err := p.connect(); err == nil {
			return nil
		} else {
			lastErr = err
		}

		select {
		case <-ctx.Done():
			return fmt.Errorf("%w: reconnect aborted: %v", ErrBrokerUnavailable, ctx.Err())
		case <-time.After(backoff):
			backoff *= 2
		}
	}
	return lastErr
}

// resetLocked closes the current channel and connection, and sets them to nil.
func (p *rabbitPublisher) resetLocked() {
	if p.ch != nil {
		_ = p.ch.Close()
		p.ch = nil
	}
	if p.conn != nil {
		_ = p.conn.Close()
		p.conn = nil
	}
}

// Ping checks if the RabbitMQ connection and channel are active.
func (p *rabbitPublisher) Ping(ctx context.Context) error {
	p.mu.Lock()
	defer p.mu.Unlock()

	if p.closed || p.conn == nil || p.conn.IsClosed() || p.ch == nil || p.ch.IsClosed() {
		return fmt.Errorf("%w: connection not active", ErrBrokerUnavailable)
	}
	return nil
}

// Close gracefully closes the RabbitMQ connection and channel.
func (p *rabbitPublisher) Close() error {
	p.mu.Lock()
	defer p.mu.Unlock()

	p.closed = true
	p.resetLocked()
	return nil
}
