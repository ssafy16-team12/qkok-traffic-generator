package main

import (
	"context"
	"errors"
	"sync"
	"sync/atomic"
	"time"
)

type stage struct {
	*plan
	film             *filmPipe
	api              *api
	stats            *metrics
	sockets          []*socket
	joined, approved atomic.Int64
	ready            chan struct{}
	gate             sync.Mutex
	next             time.Time
	phase            string
	window           time.Time
	lags             []time.Duration
	lastSend         time.Duration
}

// REST를 동시에 마친 경우에도 다음 소켓은 직전 시작 시각을 기준으로 기다린다.
func (s *stage) reserve(ctx context.Context) error {
	s.gate.Lock()
	defer s.gate.Unlock()
	if err := waitUntil(ctx, s.next); err != nil {
		return err
	}
	s.next = time.Now().Add(s.interval())
	return nil
}

func waitUntil(ctx context.Context, due time.Time) error {
	if left := time.Until(due); left > 0 {
		select {
		case <-ctx.Done():
		case <-time.After(left):
		}
	}
	return ctx.Err()
}

func (s *stage) participant(ctx context.Context, i int) string {
	v := s.People[i]
	s.stats.start(v.User, time.Now())
	csrf, err := s.api.enter(ctx, v.User, v.Token, s.JoinCode, s.Event)
	if err != nil {
		return "entry"
	}
	s.joined.Add(1)
	if s.reserve(ctx) != nil {
		return "cancelled"
	}
	conn, err := openSocket(ctx, s.api.endpoint, s.Event, v.Token, csrf)
	if err != nil {
		return "connect"
	}
	s.sockets[i] = conn
	// 하트비트나 다른 프레임만 오는 경우에도 승인 대기 시간은 늘어나지 않는다.
	timer := time.AfterFunc(10*time.Second, conn.close)
	defer timer.Stop()
	failure := "socket"
	err = conn.read(ctx, func(channel string, body []byte) error {
		ok, err := s.stats.receive(v.User, channel, body, time.Now())
		if err != nil {
			failure = "event"
			return err
		}
		if ok {
			if !timer.Stop() {
				return context.DeadlineExceeded
			}
			if s.approved.Add(1) == int64(len(s.People)) {
				close(s.ready)
			}
		}
		return nil
	})
	if errors.Is(err, errSocketExpired) {
		return "expiry"
	}
	if errors.Is(err, errStomp) {
		return "stomp"
	}
	return failure
}

func (s *stage) verify(ctx context.Context) error {
	return s.api.verify(ctx, s.People[0].Token, s.Event)
}

func (s *stage) play(ctx context.Context) string {
	s.phase = "채팅"
	s.window = time.Now()
	for i, a := range s.Actions {
		offset, end := s.slot(i)
		due, deadline := s.window.Add(offset), s.window.Add(end)
		if waitUntil(ctx, due) != nil {
			return "cancelled"
		}
		if !time.Now().Before(deadline) {
			continue
		}
		id := messageID()
		idx := a.Participant - 1
		err := s.sockets[idx].send(id, a.Text, deadline, func() error {
			now := time.Now()
			if ctx.Err() != nil {
				return ctx.Err()
			}
			if !now.Before(deadline) {
				return errMissed
			}
			if err := s.stats.sent(s.People[idx].User, id, a.Text, now, deadline); err != nil {
				return err
			}
			s.lags = append(s.lags, now.Sub(due))
			s.lastSend = now.Sub(s.window)
			return nil
		})
		if err != nil && !errors.Is(err, errMissed) {
			return "write"
		}
	}
	if waitUntil(ctx, s.window.Add(s.duration())) != nil {
		return "cancelled"
	}
	s.phase = "응답 대기"
	if waitUntil(ctx, time.Now().Add(drain)) != nil {
		return "cancelled"
	}
	return "done"
}

func (s *stage) run(parent context.Context) string {
	ctx, cancel := context.WithCancelCause(parent)
	var workers sync.WaitGroup
	defer workers.Wait()
	defer cancel(nil)
	fail := func(status string) { cancel(errors.New(status)) }
	reason := func() string {
		if errors.Is(context.Cause(ctx), context.Canceled) {
			return "interrupted"
		}
		if errors.Is(context.Cause(ctx), context.DeadlineExceeded) {
			return "expiry"
		}
		return context.Cause(ctx).Error()
	}
	for i := range s.People {
		if i > 0 && waitUntil(ctx, time.Now().Add(s.interval())) != nil {
			return reason()
		}
		if ctx.Err() != nil {
			return reason()
		}
		if s.film != nil && !s.film.waitEntry(ctx) {
			return reason()
		}
		workers.Go(func() { fail(s.participant(ctx, i)) })
	}
	s.phase = "구독 대기"
	select {
	case <-ctx.Done():
		return reason()
	case <-time.After(time.Minute):
		return "timeout"
	case <-s.ready:
	}
	if s.verify(ctx) != nil {
		fail("verify")
		return reason()
	}
	if time.Until(time.Unix(s.Expiry, 0)) <= s.duration()+drain {
		return "expiry"
	}
	workers.Go(func() {
		tick := time.NewTicker(5 * time.Second)
		defer tick.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-tick.C:
				if s.verify(ctx) != nil {
					fail("verify")
					return
				}
			}
		}
	})
	if s.film != nil {
		fail(s.film.serve(ctx, s))
		return reason()
	}
	fail(s.play(ctx))
	return reason()
}

// 종료 시 모든 수신 작업을 회수한 뒤에만 지표를 읽는다.
func execute(parent context.Context, p *plan, progress func([]int)) map[string]any {
	if err := p.validate(); err != nil {
		return map[string]any{"status": err.Error()}
	}
	client, err := newAPI(p)
	if err != nil {
		return map[string]any{"status": "invalid_origin"}
	}
	defer client.close()
	ctx, cancel := context.WithDeadline(parent, time.Unix(p.Expiry, 0))
	defer cancel()
	s := stage{plan: p, api: client, stats: newMetrics(p.Event, len(p.People)), sockets: make([]*socket, len(p.People)), ready: make(chan struct{}), phase: "입장"}
	start := time.Now()
	finished := make(chan struct{})
	go func() {
		defer close(finished)
		tick := time.NewTicker(5 * time.Second)
		defer tick.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-tick.C:
				if progress != nil {
					m := s.stats
					m.mu.Lock()
					counts := []int{int(s.joined.Load()), len(m.approvals), len(m.ids), len(m.acks)}
					m.mu.Unlock()
					progress(counts)
				}
			}
		}
	}()
	status := s.run(ctx)
	cancel()
	<-finished
	row := s.stats.report()
	row["phase"] = s.phase
	row["joined"] = s.joined.Load()
	row["status"] = status
	row["send_lag_ms"] = distribution(s.lags)
	if !s.window.IsZero() {
		row["entry_s"] = s.window.Sub(start).Seconds()
	}
	if len(s.lags) > 0 {
		row["last_send_ms"] = float64(s.lastSend) / 1e6
	}
	return row
}
