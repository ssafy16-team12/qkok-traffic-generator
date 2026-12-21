package main

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"sync"
	"sync/atomic"
	"time"
)

// Python이 호스트 조작과 OPEN 확인을 담당한다. 워커는 승인된 세션과
// 수신 대조를 장면 사이에도 유지하고 한 번에 한 발화 구간만 받는다.
type filmCommand struct {
	Op       string
	Actions  []action
	Deadline int64 // Unix 나노초. 부모 파이프에서 지난 시간도 기한에 포함한다.
	Burst    bool
}

type filmPipe struct {
	commands chan filmCommand
	paused   atomic.Bool
	ready    atomic.Bool
	mu       sync.Mutex
	out      *json.Encoder
}

func (f *filmPipe) emit(data map[string]any) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	return f.out.Encode(data)
}

func (f *filmPipe) read(ctx context.Context, in *bufio.Reader, cancel context.CancelFunc) {
	defer cancel()
	for {
		line, err := in.ReadBytes('\n')
		var cmd filmCommand
		if err != nil || len(line) > 1<<20 || json.Unmarshal(line, &cmd) != nil {
			return
		}
		switch cmd.Op {
		case "pause":
			f.paused.Store(true)
		case "resume":
			f.paused.Store(false)
		case "send", "stats", "stop":
			if !f.ready.Load() {
				return
			}
			select {
			case f.commands <- cmd:
			case <-ctx.Done():
				return
			}
		default:
			return
		}
	}
}

func (f *filmPipe) waitEntry(ctx context.Context) bool {
	for f.paused.Load() {
		select {
		case <-ctx.Done():
			return false
		case <-time.After(50 * time.Millisecond):
		}
	}
	return ctx.Err() == nil
}

func (cmd filmCommand) valid(people int) bool {
	// 최대 1,250명이 3초간 12개 구간에 나누어 응모한다.
	if len(cmd.Actions) == 0 || len(cmd.Actions) > 105 || (!cmd.Burst && len(cmd.Actions) != 1) || (cmd.Burst && people > 2500) {
		return false
	}
	used := make(map[int]bool)
	for _, a := range cmd.Actions {
		if a.Participant < 1 || a.Participant > people || used[a.Participant] {
			return false
		}
		used[a.Participant] = true
	}
	return true
}

func (f *filmPipe) send(ctx context.Context, s *stage, c filmCommand) string {
	if !c.valid(len(s.People)) {
		return "plan"
	}
	deadline := time.Unix(0, c.Deadline)
	if time.Until(deadline) > 300*time.Second || (c.Burst && time.Until(deadline) > 250*time.Millisecond) {
		return "plan"
	}
	sent := 0
	for _, a := range c.Actions {
		if ctx.Err() != nil {
			return "interrupted"
		}
		if f.paused.Load() || !time.Now().Before(deadline) {
			break
		}
		idx := a.Participant - 1
		id := messageID()
		err := s.sockets[idx].send(id, a.Text, deadline, func() error {
			if ctx.Err() != nil || f.paused.Load() {
				return errMissed
			}
			return s.stats.sent(s.People[idx].User, id, a.Text, time.Now(), deadline)
		})
		if errors.Is(err, errMissed) {
			break
		}
		if err != nil {
			return "write"
		}
		sent++
	}
	if f.emit(map[string]any{"op": "sent", "count": sent}) != nil {
		return "interrupted"
	}
	return ""
}

func (f *filmPipe) serve(ctx context.Context, s *stage) string {
	f.ready.Store(true)
	if f.emit(map[string]any{"op": "ready"}) != nil {
		return "interrupted"
	}
	for {
		select {
		case <-ctx.Done():
			return "interrupted"
		case c := <-f.commands:
			switch c.Op {
			case "stop":
				return "done"
			case "stats":
				if f.emit(map[string]any{"op": "stats", "stats": s.stats.snapshot(true)}) != nil {
					return "interrupted"
				}
			case "send":
				if reason := f.send(ctx, s, c); reason != "" {
					return reason
				}
			default:
				return "plan"
			}
		}
	}
}

func runFilm(parent context.Context, p *plan, in *bufio.Reader, out *json.Encoder) {
	n := len(p.People)
	if p.Mode != "local" || p.Origin != "https://localhost:58443" || p.validatePeople() != nil || len(p.Actions) != 0 || time.Until(time.Unix(p.Expiry, 0)) <= time.Duration(n-1)*p.interval()+drain {
		out.Encode(map[string]any{"op": "final", "status": "plan"})
		return
	}
	api, err := newAPI(p)
	if err != nil {
		out.Encode(map[string]any{"op": "final", "status": "invalid_origin"})
		return
	}
	defer api.close()
	ctx, cancel := context.WithDeadline(parent, time.Unix(p.Expiry, 0))
	defer cancel()
	f := &filmPipe{commands: make(chan filmCommand), out: out}
	s := &stage{plan: p, film: f, api: api, stats: newMetrics(p.Event, n), sockets: make([]*socket, n), ready: make(chan struct{})}
	s.stats.virtual = make(map[int64]bool, n)
	for _, v := range p.People {
		s.stats.virtual[v.User] = true
	}
	go f.read(ctx, in, cancel)
	var progress sync.WaitGroup
	progress.Go(func() {
		ticker := time.NewTicker(time.Second)
		defer ticker.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-ticker.C:
				if f.ready.Load() {
					return
				}
				if f.emit(map[string]any{"op": "entry", "joined": s.joined.Load(), "approved": s.approved.Load()}) != nil {
					cancel()
					return
				}
			}
		}
	})
	status := s.run(ctx)
	cancel()
	progress.Wait()
	f.emit(map[string]any{"op": "final", "status": status, "stats": s.stats.snapshot(true), "joined": s.joined.Load()})
}
