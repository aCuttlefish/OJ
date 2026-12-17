package mq

import (
	"context"
	"errors"
	"testing"
	"time"

	amqp "github.com/rabbitmq/amqp091-go"

	"oj-microservices/problem-submission/internal/model"
)

func TestConfirm(t *testing.T) {
	for _, tc := range []struct {
		name                   string
		ack, returned, success bool
	}{
		{"routed", true, false, true},
		{"returned before acknowledgement", true, true, false},
		{"negative acknowledgement", false, false, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			acks := make(chan amqp.Confirmation, 1)
			returns := make(chan amqp.Return, 1)
			if tc.returned {
				returns <- amqp.Return{}
			}
			acks <- amqp.Confirmation{Ack: tc.ack}
			if err := confirm(context.Background(), acks, returns); (err == nil) != tc.success {
				t.Fatalf("unexpected confirmation result: %v", err)
			}
		})
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if err := confirm(ctx, nil, nil); !errors.Is(err, context.Canceled) {
		t.Fatalf("cancellation: %v", err)
	}
	closed := make(chan amqp.Confirmation)
	close(closed)
	if confirm(context.Background(), closed, nil) == nil {
		t.Fatal("closed channel acknowledged a publish")
	}
}

func TestUnavailablePublisher(t *testing.T) {
	p := New("", "", "", "")
	if !errors.Is(p.Publish(context.Background(), model.Task{}), amqp.ErrClosed) {
		t.Fatal("expected closed publisher")
	}
	p.ready.Store(true)
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Millisecond)
	defer cancel()
	if !errors.Is(p.Publish(ctx, model.Task{}), context.DeadlineExceeded) {
		t.Fatal("expected bounded queue wait")
	}
}
