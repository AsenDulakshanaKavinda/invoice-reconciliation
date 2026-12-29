package responses


import (
	"log"

	"github.com/gin-gonic/gin"
)

func Error(c *gin.Context, status int, message string, err error) {
	log.Printf("%s: %v", message, err)
	c.JSON(status, gin.H{
		"success": false,
		"error": gin.H{
			"message": message,
		},
	})
}

func Success(c *gin.Context, status int, message string, data any) {
	c.JSON(status, gin.H{
		"success": true,
		"message": message,
		"data":    data,
	})
}