package routes

import (
	"ingestion/internal/events"
	handlers "ingestion/internal/http"
	"ingestion/internal/storage"

	"github.com/gin-gonic/gin"
)


func SetupRouter(
	store storage.InvoiceStore,
	publisher events.EventPublisher,
) *gin.Engine {
	router := gin.New()

	router.Use(
		gin.Logger(),
		gin.Recovery(),
	)

	invoiceHandler := handlers.NewInvoiceHandler(
		store,
		publisher,
	)

	api := router.Group("/api/v1") 
	{
		api.POST("/invoices", invoiceHandler.UploadInvoice)
	}

	return router



}