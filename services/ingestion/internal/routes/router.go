package routes

import (
	"ingestion/internal/events"
	handlers "ingestion/internal/http"
	"ingestion/internal/storage"
	"net/http"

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

	router.GET("/healthz", func(c *gin.Context) {
		c.JSON(http.StatusOK, gin.H{
			"status": "alive",
		})
	})

	router.GET("/readyz", func(c *gin.Context) {
		if err := store.Ping(c.Request.Context()); err != nil {
			c.JSON(http.StatusServiceUnavailable, gin.H{
				"status": "not_ready",
				"error":  "object storage unavailable",
			})
			return
		}

		if err := publisher.Ping(c.Request.Context()); err != nil {
			c.JSON(http.StatusServiceUnavailable, gin.H{
				"status": "not_ready",
				"error":  "message broker unavailable",
			})
			return
		}

		c.JSON(http.StatusOK, gin.H{
			"status": "ready",
		})
	})

	return router

}
