// Package storage provides the object-storage boundary for ingestion service.
//
// In ingestion service, object storage acts as the compliance source of truth for raw
// invoice documents. This package isolates the MinIO/S3 SDK behind the InvoiceStore
// interface so HTTP handlers and unit tests interact strictly with domain models,
// deterministic lineage rules, and translated error categories.
//
// Core responsibilities include:
//   - Client Lifecycle & Health: Managing a thread-safe S3-compatible client, optional
//     bucket provisioning, and fast readiness checks for /readyz.
//   - Canonical Lineage: Enforcing the YYYY/MM/DD/{audit_run_id}.pdf key convention
//     and attaching immutable audit metadata and tags to every uploaded object.
//   - Streaming Integrity: Calculating and verifying SHA-256 digests on the fly via
//     io.TeeReader so large batch uploads do not buffer completely in memory.
//   - Presigned Access & Receipts: Issuing short-lived PUT/GET URLs and performing
//     lightweight metadata lookups for idempotent upload verification.
//   - Error Translation: Mapping transport timeouts and S3 error codes into typed
//     sentinel errors (ErrNotFound, ErrPermissionDenied, ErrTransient, ErrInvalidObject).
//
// Asynchronous event publishing (RabbitMQ) and downstream PDF/ERP reconciliation
// logic are intentionally excluded from this package to keep storage writes auditable
// and decoupled from workflow orchestration.

package storage

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"path/filepath"
	"strings"
	"time"

	"github.com/minio/minio-go/v7"
	"github.com/minio/minio-go/v7/pkg/credentials"
)

// domain errors for HTTP handler translation
var (
	ErrNotFound         = errors.New("storage: object not found")
	ErrPermissionDenied = errors.New("storage: permission or bucket policy denied")
	ErrTransient        = errors.New("storage: transient network or timeout failure")
	ErrInvalidObject    = errors.New("storage: invalid object metadata or checksum mismatch")
)

// MinIOConfig defines the configuration for connecting to a MinIO or S3-compatible object storage service.
type MinIOConfig struct {
	Endpoint        string
	Region          string
	AccessKeyID     string
	SecretAccessKey string
	Bucket          string // e.g., "invoices-raw"
	UseSSL          bool
	ForcePathStyle  bool // true for MinIO, false for AWS S3
	AutoCreate      bool // Automatically create the bucket if it doesn't exist
	RequestTimeout  time.Duration
}

// UploadRequest represents the parameters required to upload an invoice to the storage backend.
type UploadRequest struct {
	AuditRunID       string
	IngestedAt       time.Time
	SourceType       string
	OriginalFilename string
	ContentType      string
	Size             int64
	ExpectedSHA256   string // Optional: verify against stream if provided
	Body             io.Reader
}

// ObjectReceipt represents the metadata returned after a successful upload of an invoice to the storage backend.
type ObjectReceipt struct {
	Bucket       string
	Key          string
	ETag         string
	VersionID    string
	SHA256       string
	Size         int64
	LastModified time.Time
	Metadata     map[string]string
}

// InvoiceStore is the mockable boundary for handlers.
type InvoiceStore interface {
	UploadInvoice(ctx context.Context, req UploadRequest) (ObjectReceipt, error)
	PresignPut(ctx context.Context, auditRunID string, ingestedAt time.Time, ttl time.Duration) (string, string, error)
	PresignGet(ctx context.Context, key string, ttl time.Duration) (string, error)
	HeadInvoice(ctx context.Context, key string) (ObjectReceipt, error)
	Ping(ctx context.Context) error
}

type minioStore struct {
	client *minio.Client
	bucket string
}

func NewMinioStore(ctx context.Context, cfg MinIOConfig) (InvoiceStore, error) {
	lookup := minio.BucketLookupAuto
	if cfg.ForcePathStyle {
		lookup = minio.BucketLookupPath
	}

	transport := &http.Transport{
		ResponseHeaderTimeout: cfg.RequestTimeout,
		DialContext: (&net.Dialer{
			Timeout:   5 * time.Second,
			KeepAlive: 30 * time.Second,
		}).DialContext,
	}

	client, err := minio.New(cfg.Endpoint, &minio.Options{
		Creds:        credentials.NewStaticV4(cfg.AccessKeyID, cfg.SecretAccessKey, ""),
		Secure:       cfg.UseSSL,
		Region:       cfg.Region,
		BucketLookup: lookup,
		Transport:    transport,
	})
	if err != nil {
		return nil, fmt.Errorf("init minio client: %w", err)
	}

	store := &minioStore{
		client: client,
		bucket: cfg.Bucket,
	}

	if cfg.AutoCreate {
		exists, err := client.BucketExists(ctx, cfg.Bucket)
		if err != nil {
			return nil, err
		}
		if !exists {
			if err := client.MakeBucket(ctx, cfg.Bucket, minio.MakeBucketOptions{Region: cfg.Region}); err != nil {
				return nil, err
			}
		}
	}

	return store, nil
}

// CanonicalKey enforces YYYY/MM/DD/{audit_run_id}.pdf inside the invoices-raw bucket.
func CanonicalKey(auditRunID string, ts time.Time) (string, error) {
	cleanID := strings.TrimSpace(auditRunID)
	if cleanID == "" || strings.Contains(cleanID, "/") || strings.Contains(cleanID, "..") {
		return "", fmt.Errorf("%w: invalid audit_run_id", ErrInvalidObject)
	}
	utc := ts.UTC()
	return fmt.Sprintf("%04d/%02d/%02d/%s.pdf", utc.Year(), utc.Month(), utc.Day(), cleanID), nil
}

// Ping checks if the configured bucket exists and is accessible.
func (s *minioStore) Ping(ctx context.Context) error {
	checkCtx, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()

	exists, err := s.client.BucketExists(checkCtx, s.bucket)
	if err != nil {
		return mapError(err)
	}

	if !exists {
		return fmt.Errorf("%w: bucket %s missing", ErrNotFound, s.bucket)
	}
	return nil
}

// UploadInvoice uploads an invoice to the configured MinIO/S3 bucket and returns an ObjectReceipt with metadata.
func (s *minioStore) UploadInvoice(ctx context.Context, req UploadRequest) (ObjectReceipt, error) {
	if req.Body == nil || req.Size <= 0 {
		return ObjectReceipt{}, fmt.Errorf("%w: empty stream or unknown size", ErrInvalidObject)
	}

	key, err := CanonicalKey(req.AuditRunID, req.IngestedAt)
	if err != nil {
		return ObjectReceipt{}, mapError(err)
	}

	hasher := sha256.New()
	stream := io.TeeReader(req.Body, hasher)

	safeFilename := filepath.Base(req.OriginalFilename)
	userMeta := map[string]string{
		"audit-run-id":      req.AuditRunID,
		"source-type":       req.SourceType,
		"original-filename": safeFilename,
		"ingested-at":       req.IngestedAt.UTC().Format(time.RFC3339),
	}

	contentType := req.ContentType
	if contentType == "" {
		contentType = "application/pdf"
	}

	info, err := s.client.PutObject(ctx, s.bucket, key, stream, req.Size, minio.PutObjectOptions{
		ContentType:  contentType,
		UserMetadata: userMeta,
		UserTags: map[string]string{
			"audit_run_id": req.AuditRunID,
			"source_type":  req.SourceType,
		},
	})

	if err != nil {
		return ObjectReceipt{}, mapError(err)
	}

	computedSHA := hex.EncodeToString(hasher.Sum(nil))
	if req.ExpectedSHA256 != "" && !strings.EqualFold(req.ExpectedSHA256, computedSHA) {
		// Clean up the corrupted/mismatched upload so partial lineage is not left behind
		_ = s.client.RemoveObject(context.Background(), s.bucket, key, minio.RemoveObjectOptions{VersionID: info.VersionID})
		return ObjectReceipt{}, fmt.Errorf("%w: expected sha256 %s, got %s", ErrInvalidObject, req.ExpectedSHA256, computedSHA)
	}

	return ObjectReceipt{
		Bucket:       info.Bucket,
		Key:          info.Key,
		ETag:         strings.Trim(info.ETag, `"`),
		VersionID:    info.VersionID,
		SHA256:       computedSHA,
		Size:         info.Size,
		LastModified: info.LastModified,
		Metadata:     userMeta,
	}, nil

}

// PresignPut generates a presigned URL for uploading an invoice to the storage backend.
func (s *minioStore) PresignPut(ctx context.Context, auditRunID string, ingestedAt time.Time, ttl time.Duration) (string, string, error) {
	key, err := CanonicalKey(auditRunID, ingestedAt)
	if err != nil {
		return "", "", mapError(err)
	}
	u, err := s.client.PresignedPutObject(ctx, s.bucket, key, ttl)
	if err != nil {
		return "", "", mapError(err)
	}
	return u.String(), key, mapError(err)
}

// HeadInvoice retrieves the metadata of an invoice stored in the backend without downloading the object itself.
func (s *minioStore) PresignGet(ctx context.Context, key string, ttl time.Duration) (string, error) {
	u, err := s.client.PresignedGetObject(ctx, s.bucket, key, ttl, make(url.Values))
	if err != nil {
		return "", mapError(err)
	}
	return u.String(), nil
}

// HeadInvoice retrieves the metadata of an invoice stored in the backend without downloading the object itself.
func (s *minioStore) HeadInvoice(ctx context.Context, key string) (ObjectReceipt, error) {
	stat, err := s.client.StatObject(ctx, s.bucket, key, minio.StatObjectOptions{})
	if err != nil {
		return ObjectReceipt{}, err
	}
	return ObjectReceipt{
		Bucket:       s.bucket,
		Key:          stat.Key,
		ETag:         strings.Trim(stat.ETag, `"`),
		VersionID:    stat.VersionID,
		Size:         stat.Size,
		LastModified: stat.LastModified,
		Metadata:     stat.UserMetadata,
	}, nil
}

// mapError translates MinIO/S3 errors into domain-specific errors for HTTP handler translation.
func mapError(err error) error {
	if err == nil {
		return nil
	}
	if errors.Is(err, context.DeadlineExceeded) || errors.Is(err, context.Canceled) {
		return fmt.Errorf("%w: %v", ErrTransient, err)
	}
	var netErr net.Error
	if errors.As(err, &netErr) && netErr.Timeout() {
		return fmt.Errorf("%w: %v", ErrTransient, err)
	}

	errResp := minio.ToErrorResponse(err)
	switch errResp.Code {
	case "NoSuchKey", "NoSuchBucket", "NotFound":
		return fmt.Errorf("%w: %s", ErrNotFound, errResp.Message)
	case "AccessDenied", "AccountProblem", "InvalidAccessKeyId", "SignatureDoesNotMatch":
		return fmt.Errorf("%w: %s", ErrPermissionDenied, errResp.Message)
	case "RequestTimeout", "SlowDown", "ServiceUnavailable", "InternalError":
		return fmt.Errorf("%w: %s", ErrTransient, errResp.Message)
	case "EntityTooSmall", "EntityTooLarge", "InvalidArgument", "BadDigest":
		return fmt.Errorf("%w: %s", ErrInvalidObject, errResp.Message)
	default:
		return fmt.Errorf("storage: unexpected error (%s): %w", errResp.Code, err)
	}
}
