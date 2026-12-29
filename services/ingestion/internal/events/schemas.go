package events

import (
	"context"
	"crypto/tls"
	"errors"
	"time"
)

const (
	SchemaVersion        = "1.0.0"
	EventInvoiceIngested = "invoice.ingested"
)

// Domain errors for HTTP handler translation.
var (
	ErrBrokerUnavailable = errors.New("events: rabbitmq connection or channel unavailable")
	ErrPublishRejected   = errors.New("events: message NACKed or unroutable")
	ErrInvalidPayload    = errors.New("events: invalid contract payload or serialization error")
)

type RabbitMQConfig struct {
	URI             string
	Exchange        string // e.g., "reconflow.events"
	Queue           string // e.g., "reconflow.invoice.ingested"
	DLXExchange     string // e.g., "reconflow.dlx"
	DLQQueue        string // e.g., "reconflow.invoice.dlq"
	DLQRoutingKey   string // e.g., "invoice.ingested.dlq"
	RoutingKey      string // e.g., "invoice.ingested"
	DeclareTopology bool   // True in dev/staging; false if IAM restricts topology edits
	Heartbeat       time.Duration
	DialTimeout     time.Duration
	PublishTimeout  time.Duration
	TLSConfig       *tls.Config
}

// InvoiceIngestedEvent aligns with shared/contracts/invoice_ingested.schema.json.
type InvoiceIngestedEvent struct {
	SchemaVersion    string    `json:"schema_version"`
	EventID          string    `json:"event_id"`
	AuditRunID       string    `json:"audit_run_id"`
	S3Bucket         string    `json:"s3_bucket"`
	S3Key            string    `json:"s3_key"`
	FileSHA256       string    `json:"file_sha256"`
	SourceType       string    `json:"source_type"`
	OriginalFilename string    `json:"original_filename"`
	IngestedAt       time.Time `json:"ingested_at"`
}

// EventPublisher is the mockable boundary for handlers and unit tests.
type EventPublisher interface {
	PublishInvoiceIngested(ctx context.Context, evt InvoiceIngestedEvent) error
	Ping(ctx context.Context) error
	Close() error
}
