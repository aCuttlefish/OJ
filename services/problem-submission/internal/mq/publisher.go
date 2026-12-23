// Package mq owns one RabbitMQ publishing channel and its reconnection loop.
package mq

import (
	"context"
	"encoding/json"
	"errors"
	"log/slog"
	"net"
	"sync/atomic"
	"time"

	amqp "github.com/rabbitmq/amqp091-go"

	"oj-microservices/problem-submission/internal/model"
)

type Publisher struct {
	url, exchange, queue, routingKey string
	ready                            atomic.Bool
	jobs                             chan request
}

type request struct {
	ctx  context.Context
	body []byte
	done chan error
}

func New(url, exchange, queue, routingKey string) *Publisher {
	return &Publisher{url: url, exchange: exchange, queue: queue, routingKey: routingKey, jobs: make(chan request)}
}

func (p *Publisher) Ready() bool { return p.ready.Load() }

func (p *Publisher) Publish(ctx context.Context, task model.Task) error {
	if !p.Ready() {
		return amqp.ErrClosed
	}
	body, err := json.Marshal(task)
	if err != nil {
		return err
	}
	req := request{ctx: ctx, body: body, done: make(chan error, 1)}
	select {
	case p.jobs <- req:
	case <-ctx.Done():
		return ctx.Err()
	}
	select {
	case err := <-req.done:
		return err
	case <-ctx.Done():
		return ctx.Err()
	}
}

func (p *Publisher) Run(ctx context.Context) {
	for ctx.Err() == nil {
		err := p.session(ctx)
		if ctx.Err() != nil {
			return
		}
		slog.Warn("RabbitMQ unavailable, retrying in 2s", "error", err)
		select {
		case <-ctx.Done():
			return
		case <-time.After(2 * time.Second):
		}
	}
}

func (p *Publisher) session(ctx context.Context) error {
	var socket net.Conn
	conn, err := amqp.DialConfig(p.url, amqp.Config{
		Heartbeat: 5 * time.Second,
		Dial: func(network, addr string) (net.Conn, error) {
			c, err := amqp.DefaultDial(3*time.Second)(network, addr)
			socket = c
			return c, err
		},
	})
	if err != nil {
		return err
	}
	defer func() { _ = conn.CloseDeadline(time.Now().Add(time.Second)) }()
	ch, err := conn.Channel()
	if err != nil {
		return err
	}
	if err = ch.ExchangeDeclare(p.exchange, "direct", true, false, false, false, nil); err != nil {
		return err
	}
	if _, err = ch.QueueDeclare(p.queue, true, false, false, false, nil); err != nil {
		return err
	}
	if err = ch.QueueBind(p.queue, p.routingKey, p.exchange, false, nil); err != nil {
		return err
	}
	if err = ch.Confirm(false); err != nil {
		return err
	}

	closed := ch.NotifyClose(make(chan *amqp.Error, 1))
	returns := ch.NotifyReturn(make(chan amqp.Return, 1))
	confirms := ch.NotifyPublish(make(chan amqp.Confirmation, 1))
	p.ready.Store(true)
	defer p.ready.Store(false)

	// One in-flight message per channel keeps basic.return and confirm paired.
	// Discard the channel on an ambiguous failure, never resend an unconfirmed job.
	for {
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-closed:
			return amqp.ErrClosed
		case req := <-p.jobs:
			if err := req.ctx.Err(); err != nil {
				req.done <- err
				continue
			}
			// amqp091-go does not cancel an in-progress socket write via context.
			deadline, _ := req.ctx.Deadline()
			_ = socket.SetWriteDeadline(deadline)
			err = ch.PublishWithContext(req.ctx, p.exchange, p.routingKey, true, false, amqp.Publishing{
				ContentType: "application/json", DeliveryMode: amqp.Persistent, Body: req.body,
			})
			_ = socket.SetWriteDeadline(time.Time{})
			if err == nil {
				err = confirm(req.ctx, confirms, returns)
			}
			req.done <- err
			if err != nil {
				return err
			}
		}
	}
}

func confirm(ctx context.Context, acks <-chan amqp.Confirmation, returns <-chan amqp.Return) error {
	select {
	case <-ctx.Done():
		return ctx.Err()
	case ack, ok := <-acks:
		if !ok || !ack.Ack {
			return errors.New("missing RabbitMQ publisher acknowledgement")
		}
		// For mandatory publishes RabbitMQ sends basic.return before basic.ack.
		select {
		case <-returns:
			return errors.New("RabbitMQ returned an unroutable task")
		default:
			return nil
		}
	}
}
