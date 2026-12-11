package main

import (
	"context"
	"fmt"
	"net/http"
	"net/url"
	"runtime"
	"time"

	"github.com/coder/websocket"
	"github.com/coder/websocket/wsjson"
)

type serverMessage struct {
	Type   string `json:"type"`
	ID     string `json:"job_id"`
	Action string `json:"action"`
	Script string `json:"script"`
	Reason string `json:"reason"`
}

func runWebSocket(ctx context.Context, endpoint *url.URL, reg Registration, name string, input <-chan string, confirmDiagnostics, autoApprove bool, workspace codeWorkspace) {
	if endpoint.Scheme == "https" {
		endpoint.Scheme = "wss"
	} else {
		endpoint.Scheme = "ws"
	}
	endpoint.Path += "/runner/ws"
	connected := false
	for ctx.Err() == nil {
		dialCtx, cancel := context.WithTimeout(ctx, 10*time.Second)
		headers := http.Header{"Authorization": {"Bearer " + reg.Token}}
		if !confirmDiagnostics {
			headers.Set("X-Runner-Auto-Diagnostics", "1")
		}
		if workspace.mode != "" {
			headers.Set("X-Runner-Code-Mode", workspace.mode)
			if autoApprove {
				headers.Set("X-Runner-Code-Auto-Approve", "1")
			}
		}
		conn, response, err := websocket.Dial(dialCtx, endpoint.String(), &websocket.DialOptions{
			HTTPClient: httpc,
			HTTPHeader: headers,
		})
		cancel()
		if err == nil {
			conn.SetReadLimit(128 * 1024)
			err = serveConnection(ctx, conn, name, input, confirmDiagnostics, autoApprove, workspace, &connected)
		}
		if ctx.Err() != nil {
			return
		}
		if response != nil && (response.StatusCode == http.StatusUnauthorized || response.StatusCode == http.StatusForbidden) {
			fmt.Println("WebSocket session ended; download a fresh package.")
			return
		} else {
			emitUI("offline", "")
			fmt.Println("WebSocket disconnected; reconnecting:", err)
		}
		select {
		case <-ctx.Done():
		case <-time.After(2 * time.Second):
		}
	}
}

func serveConnection(parent context.Context, conn *websocket.Conn, name string, input <-chan string, confirmDiagnostics, autoApprove bool, workspace codeWorkspace, connected *bool) error {
	ctx, cancel := context.WithCancel(parent)
	defer conn.CloseNow()
	defer cancel()
	messages := make(chan serverMessage)
	readError := make(chan error, 1)
	go func() {
		for {
			var message serverMessage
			readCtx, stop := context.WithTimeout(ctx, 18*time.Second)
			err := wsjson.Read(readCtx, conn, &message)
			stop()
			if err != nil {
				cancel()
				readError <- err
				return
			}
			select {
			case messages <- message:
			case <-ctx.Done():
				return
			}
		}
	}()

	tick := time.NewTicker(5 * time.Second)
	defer tick.Stop()
	var jobID string
	var stopJob context.CancelFunc
	var result <-chan Result
	defer func() {
		if stopJob != nil {
			stopJob()
			<-result // Wait for cancellation before a new socket can receive tasks.
		}
	}()
	send := func(message any) error {
		writeCtx, stop := context.WithTimeout(ctx, 5*time.Second)
		defer stop()
		return wsjson.Write(writeCtx, conn, message)
	}
	for {
		select {
		case <-ctx.Done():
			select {
			case err := <-readError:
				return err
			default:
				return ctx.Err()
			}
		case <-tick.C:
			if err := send(map[string]string{"type": "heartbeat"}); err != nil {
				return err
			}
		case message := <-messages:
			switch message.Type {
			case "heartbeat":
			case "ready":
				label := "Connected"
				if *connected {
					label = "Reconnected"
				}
				*connected = true
				fmt.Printf("%s: %s (%s/%s), WebSocket\n", label, name, runtime.GOOS, runtime.GOARCH)
				connectedLabel := name
				if workspace.mode != "" {
					connectedLabel += "\n工作目录: " + workspace.dir
				}
				emitUI("connected", connectedLabel)
			case "job":
				if stopJob != nil {
					return fmt.Errorf("received another job before finishing %s", jobID)
				}
				jobID = message.ID
				jobCtx, stop := context.WithCancel(ctx)
				stopJob = stop
				done := make(chan Result, 1)
				result = done
				go func() {
					done <- execute(jobCtx, Job{ID: message.ID, Action: message.Action, Script: message.Script}, input, confirmDiagnostics, autoApprove, workspace, func() error {
						return send(map[string]string{"type": "started", "job_id": message.ID})
					})
				}()
			case "cancel":
				if stopJob != nil && jobID == message.ID {
					fmt.Printf("\nTask stopped: %s\n", message.Reason)
					stopJob()
				}
			default:
				return fmt.Errorf("unknown WebSocket message: %s", message.Type)
			}
		case finished := <-result:
			stopJob()
			stopJob, result = nil, nil
			message := struct {
				Type string `json:"type"`
				Result
			}{Type: "result", Result: finished}
			if err := send(message); err != nil {
				return err
			}
			fmt.Println("Finished:", finished.Status)
			emitUI("finished", finished.Status)
		}
	}
}
