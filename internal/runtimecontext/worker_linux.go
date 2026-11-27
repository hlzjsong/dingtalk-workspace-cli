//go:build linux && !openharmony

package runtimecontext

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"os/exec"
	"time"
)

const runtimeWorkerArgument = "--_dws-runtime-context-worker=1"
const maxWorkerBytes = 64 * 1024

var runtimeWorkerCommand = exec.CommandContext

func newDefaultProvider() *provider {
	return &provider{worker: resolveInWorker, timeout: defaultTimeout}
}

// The token crosses only the child's private stdout pipe, never argv, the
// environment, a file, or the public CLI's output. Native stderr is discarded.
type workerResult struct {
	State         State  `json:"state"`
	Token         string `json:"token,omitempty"`
	ErrorCategory string `json:"error_category,omitempty"`
	CallbackCode  *int32 `json:"callback_code,omitempty"`
}

// RunWorker bypasses public command execution and telemetry.
// Resolve the verified embedded payload again rather than accepting
// an arbitrary library path from arguments or the environment.
func RunWorker(args []string, output io.Writer) (bool, int) {
	if len(args) != 1 || args[0] != runtimeWorkerArgument {
		return false, 0
	}
	result := newProvider(startNative, resolveLibraryPath, defaultTimeout).resolve()
	response := workerResult{State: result.State, Token: result.token, ErrorCategory: result.ErrorCategory}
	if result.hasCallbackCode {
		response.CallbackCode = &result.callbackCode
	}
	if json.NewEncoder(output).Encode(response) != nil {
		return true, 1
	}
	return true, 0
}

func resolveInWorker(timeout time.Duration) Result {
	started := time.Now()
	result := Result{State: StateError, PayloadVersion: PayloadVersion, Environment: Environment, ErrorCategory: "worker_failed"}
	executable, err := osExecutable()
	if err != nil {
		result.Elapsed = time.Since(started)
		return result
	}
	ctx, cancel := context.WithTimeout(context.Background(), timeout)
	defer cancel()
	command := runtimeWorkerCommand(ctx, executable, runtimeWorkerArgument)
	var output boundedWorkerOutput
	command.Stdout = &output
	// Do not inherit user stdin, stdout or stderr. WaitDelay also bounds pipe
	// cleanup if a native descendant inherits the worker's stdout descriptor.
	command.WaitDelay = 100 * time.Millisecond
	err = command.Run() // CommandContext kills on deadline; Run always reaps it.
	result.Elapsed = time.Since(started)
	if ctx.Err() != nil {
		result.State, result.ErrorCategory = StateTimeout, "initialization_timeout"
		return result
	}
	if err != nil {
		return result
	}
	if output.overflow {
		result.ErrorCategory = "invalid_worker_result"
		return result
	}
	return decodeWorkerResult(output.buffer.Bytes(), result)
}

// Drain excess output without retaining it or blocking the child. In
// particular, native diagnostic output must not grow the parent indefinitely.
type boundedWorkerOutput struct {
	buffer   bytes.Buffer
	overflow bool
}

func (b *boundedWorkerOutput) Write(raw []byte) (int, error) {
	n := len(raw)
	if remaining := maxWorkerBytes - b.buffer.Len(); len(raw) > remaining {
		raw = raw[:remaining]
		b.overflow = true
	}
	_, _ = b.buffer.Write(raw)
	return n, nil
}

func decodeWorkerResult(raw []byte, result Result) Result {
	result.ErrorCategory = "invalid_worker_result"
	var response workerResult
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if decoder.Decode(&response) != nil || decoder.Decode(new(any)) != io.EOF {
		return result
	}
	switch response.State {
	case StateReady:
		if _, err := validateToken([]byte(response.Token)); err != nil || response.ErrorCategory != "" || response.CallbackCode != nil {
			return result
		}
	case StateUnavailable, StateError, StateTimeout:
		if response.Token != "" || !validWorkerError(response.ErrorCategory) {
			return result
		}
	default:
		return result
	}
	result.State, result.token, result.ErrorCategory = response.State, response.Token, response.ErrorCategory
	if response.CallbackCode != nil {
		result.callbackCode, result.hasCallbackCode = *response.CallbackCode, true
	}
	return result
}

func validWorkerError(category string) bool {
	switch category {
	case "unsupported_platform", "payload_unavailable", "symbol_unavailable", "binding_failed", "load_failed",
		"initialization_rejected", "callback_failed", "invalid_value", "initialization_timeout":
		return true
	default:
		return false
	}
}
