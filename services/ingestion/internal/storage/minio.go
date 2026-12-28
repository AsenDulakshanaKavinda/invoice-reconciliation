package storage

type Store struct {
	endpoint string
	accessKeyId string
	secretAccessKey string
	useSSL bool
}

func NewStore(endpoint string, accessKeyId string, secretAccessKey string, useSSL bool) *Store {
	return  &Store{
		endpoint: endpoint,
		accessKeyId: accessKeyId,
		secretAccessKey: secretAccessKey,
		useSSL: useSSL,
	}
}

