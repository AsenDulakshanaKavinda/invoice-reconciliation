package main

import (
	"context"
	"errors"
	"fmt"
	"ingestion/internal/events"
	"ingestion/internal/routes"
	"ingestion/internal/storage"
	"log"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/joho/godotenv"
)

func main() {
	ctx, stop := signal.NotifyContext(
		context.Background(),
		os.Interrupt,
		syscall.SIGTERM,
	)
	defer stop()

	if err := godotenv.Load(); err != nil && !errors.Is(err, os.ErrNotExist) {
		log.Fatal("Error loading .env file:", err)
	}

	// Initialize MinIO.
	store, err := storage.NewMinioStore(
		ctx,
		storage.MinIOConfig{
			Endpoint:        os.Getenv("MINIO_ENDPOINT"),
			Region:          os.Getenv("MINIO_REGION"),
			AccessKeyID:     os.Getenv("MINIO_ACCESS_KEY"),
			SecretAccessKey: os.Getenv("MINIO_SECRET_KEY"),
			Bucket:          os.Getenv("MINIO_BUCKET"),
			UseSSL:          false,
			ForcePathStyle:  true,
			AutoCreate:      true,
			RequestTimeout:  30 * time.Second,
		},
	)
	if err != nil {
		log.Fatalf("initialize MinIO: %v", err)
	}

	// Initialize RabbitMQ.
	publisher, err := events.NewRabbitPublisher(
		events.RabbitMQConfig{
			URI:             os.Getenv("RABBITMQ_URI"),
			Exchange:        "reconflow.events",
			Queue:           "reconflow.invoice.ingested",
			DLXExchange:     "reconflow.dlx",
			DLQQueue:        "reconflow.invoice.dlq",
			DLQRoutingKey:   "invoice.ingested.dlq",
			RoutingKey:      "invoice.ingested",
			DeclareTopology: true,
			Heartbeat:       10 * time.Second,
			DialTimeout:     5 * time.Second,
			PublishTimeout:  5 * time.Second,
		},
	)
	if err != nil {
		log.Fatalf("initialize RabbitMQ: %v", err)
	}

	// Start HTTP server.
	router := routes.SetupRouter(store, publisher)

	server := &http.Server{
		Addr:              ":8080",
		Handler:           router,
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       30 * time.Second,
		WriteTimeout:      45 * time.Second,
		IdleTimeout:       60 * time.Second,
	}

	go func() {
		log.Println("Ingestion API listening on :8080")

		if err := server.ListenAndServe(); err != nil &&
			!errors.Is(err, http.ErrServerClosed) {
			log.Printf("HTTP server error: %v", err)
			stop()
		}
	}()

	<-ctx.Done()

	shutdownCtx, cancel := context.WithTimeout(
		context.Background(),
		15*time.Second,
	)
	defer cancel()

	if err := server.Shutdown(shutdownCtx); err != nil {
		log.Printf("HTTP shutdown: %v", err)
	}

	if err := publisher.Close(); err != nil {
		log.Printf("RabbitMQ shutdown: %v", err)
	}

	log.Println("Ingestion API stopped")
}

func main01() {
	fmt.Println(os.Getenv("MINIO_ENDPOINT"))
}
