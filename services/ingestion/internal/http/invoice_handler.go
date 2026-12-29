package handlers

import (
	"fmt"
	"ingestion/internal/events"
	"ingestion/internal/responses"
	"ingestion/internal/storage"
	"io"
	"net/http"
	"path/filepath"
	"strings"
	"time"
	"uuid"

	"github.com/gin-gonic/gin"
)

const maxInvoiceSize = 20 << 20 // 20 MB

type InvoiceHandler struct {
	store     storage.InvoiceStore
	publisher events.EventPublisher
}

func NewInvoiceHandler(
	store storage.InvoiceStore,
	publisher events.EventPublisher,
) *InvoiceHandler {
	return &InvoiceHandler{
		store:     store,
		publisher: publisher,
	}
}

// UploadInvoice handles the POST /invoices endpoint for uploading invoice PDFs.
func (h *InvoiceHandler) UploadInvoice(c *gin.Context) {

	// - Read PDF file from multipart form data.
	// 1. Limit the request body size to prevent large file uploads.
	c.Request.Body = http.MaxBytesReader(
		c.Writer,
		c.Request.Body,
		maxInvoiceSize+(1<<20),
	)

	// 2. Parse the multipart form data to retrieve the uploaded file.
	fileHeader, err := c.FormFile("file")
	if err != nil {
		responses.Error(
			c,
			http.StatusBadRequest,
			"A PDF file is required",
			err,
		)
		return
	}

	// 3. check file size
	if fileHeader.Size <= 0 || fileHeader.Size > maxInvoiceSize {
		responses.Error(
			c,
			http.StatusBadRequest,
			"Invoice must be between 1 byte and 20 MB",
			err,
		)
		return
	}

	// 4. get source type
	sourceType := strings.TrimSpace(c.PostForm("source_type"))
	if sourceType == "" {
		responses.Error(
			c,
			http.StatusBadRequest,
			"source_type is required",
			err,
		)
		return
	}

	// 5. Validate the file extension to ensure it's a PDF.
	if filepath.Ext(fileHeader.Filename) != ".pdf" && !strings.EqualFold(filepath.Ext(fileHeader.Filename), ".pdf") {
		responses.Error(
			c,
			http.StatusBadRequest,
			"Only PDF files are allowed",
			err,
		)
		return
	}

	// 6. Open the uploaded file for reading and validate its content.
	file, err := fileHeader.Open()
	if err != nil {
		responses.Error(
			c,
			http.StatusInternalServerError,
			"Unable to read uploaded file",
			err,
		)
		return
	}
	defer file.Close()

	// 7. Check actual PDF signature, not just the filename.
	signature := make([]byte, 5)
	if _, err := io.ReadFull(file, signature); err != nil ||
		string(signature) != "%PDF-" {
		responses.Error(
			c,
			http.StatusBadGateway,
			"Invalid PDF file",
			err,
		)
		return
	}

	// 8. Reset the file reader to the beginning for further processing.
	if _, err := file.Seek(0, io.SeekStart); err != nil {
		responses.Error(
			c,
			http.StatusInternalServerError,
			"Unable to process uploaded file",
			err,
		)
		return
	}

	// 9. Extract the audit run ID from the request headers.
	auditRunID := strings.TrimSpace(
		c.GetHeader("Idempotency-Key"),
	)

	// 10. Generate a new UUID if the audit run ID is not provided or validate it if present.
	if auditRunID == "" {
		auditRunID = uuid.New().String()
	} else {
		parsedID, err := uuid.Parse(auditRunID)
		if err != nil {
			responses.Error(
				c,
				http.StatusBadRequest,
				"Idempotency-Key must be a valid UUID",
				err,
			)
			return
		}
		auditRunID = parsedID.String()
	}

	ingestedAt := time.Now().UTC()

	// 11. Optional client-provided checksum.
	expectedSHA := strings.TrimSpace(
		c.GetHeader("X-Content-SHA256"),
	)

	// 12. Upload file to store
	receipt, err := h.store.UploadInvoice(
		c.Request.Context(),
		storage.UploadRequest{
			AuditRunID:       auditRunID,
			IngestedAt:       ingestedAt,
			SourceType:       sourceType,
			OriginalFilename: filepath.Base(fileHeader.Filename),
			ContentType:      "application/pdf",
			Size:             fileHeader.Size,
			ExpectedSHA256:   expectedSHA,
			Body:             file,
		},
	)
	if err != nil {
		responses.Error(
			c,
			http.StatusInternalServerError,
			fmt.Sprintf("Invoice storage failed: audir run id: %s", auditRunID),
			err,
		)
		return
	}

	// 13. Publish the event after storage succeeds.
	event := events.InvoiceIngestedEvent{
		SchemaVersion:    events.SchemaVersion,
		EventID:          auditRunID,
		AuditRunID:       auditRunID,
		S3Bucket:         receipt.Bucket,
		S3Key:            receipt.Key,
		FileSHA256:       receipt.SHA256,
		SourceType:       sourceType,
		OriginalFilename: filepath.Base(fileHeader.Filename),
		IngestedAt:       ingestedAt,
	}

	// 14. publish event to the query
	err = h.publisher.PublishInvoiceIngested(
		c.Request.Context(),
		event,
	)

	if err != nil {
		responses.Error(
			c,
			http.StatusServiceUnavailable,
			fmt.Sprintf("Invoice stored but event publishing failed: audir run id: %s", auditRunID),
			err,
		)
		return
	}

	responses.Success(
		c,
		http.StatusCreated,
		"Invoice uploaded and processing event published",
		gin.H{
			"AuditRunID": auditRunID,
			"Status":     "accepted",
			"Bucket":     receipt.Bucket,
			"Key":        receipt.Key,
			"SHA256":     receipt.SHA256,
		},
	)

}
