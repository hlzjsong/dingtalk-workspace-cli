//go:build linux && !openharmony

package runtimecontext

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"os"
	"os/exec"
	"strings"
	"syscall"
	"testing"
	"time"

	"github.com/DingTalk-Real-AI/dingtalk-workspace-cli/internal/testseam"
)

// Fault injection exists only in the test binary. Production workers cannot
// select a native library, response, or fault through their environment.
func TestMain(m *testing.M) {
	if len(os.Args) == 2 && os.Args[1] == runtimeWorkerArgument {
		switch os.Getenv("DWS_RUNTIME_WORKER_TEST_MODE") {
		case "segv":
			_ = syscall.Kill(os.Getpid(), syscall.SIGSEGV)
			select {}
		case "hang":
			time.Sleep(time.Minute)
		case "oversized":
			_, _ = io.WriteString(os.Stdout, strings.Repeat("x", maxWorkerBytes+1))
		case "invalid":
			_, _ = io.WriteString(os.Stdout, "native diagnostic, not a response")
		case "nonzero":
			_ = json.NewEncoder(os.Stdout).Encode(workerResponseForTest())
			os.Exit(139)
		default:
			_ = json.NewEncoder(os.Stdout).Encode(workerResponseForTest())
		}
		os.Exit(0)
	}
	os.Exit(m.Run())
}

func workerResponseForTest() workerResult {
	return workerResult{State: StateReady, Token: "private-runtime-value"}
}

func TestCrossPlatformCoverageIsolatedRuntimeSurvivesWorkerFailures(t *testing.T) {
	for _, tc := range []struct {
		mode     string
		state    State
		category string
	}{
		{"ready", StateReady, ""},
		{"segv", StateError, "worker_failed"},
		{"nonzero", StateError, "worker_failed"},
		{"hang", StateTimeout, "initialization_timeout"},
		{"oversized", StateError, "invalid_worker_result"},
		{"invalid", StateError, "invalid_worker_result"},
	} {
		t.Run(tc.mode, func(t *testing.T) {
			t.Setenv("DWS_RUNTIME_WORKER_TEST_MODE", tc.mode)
			var child *exec.Cmd
			launches := 0
			testseam.Swap(t, &runtimeWorkerCommand, func(ctx context.Context, executable string, args ...string) *exec.Cmd {
				launches++
				child = exec.CommandContext(ctx, executable, args...)
				return child
			})
			timeout := 5 * time.Second
			if tc.mode == "hang" {
				timeout = 100 * time.Millisecond
			}
			p := &provider{worker: resolveInWorker, timeout: timeout}
			result := p.resolve()
			if result.State != tc.state || result.ErrorCategory != tc.category {
				t.Fatalf("state=%s category=%s", result.State, result.ErrorCategory)
			}
			if child == nil || child.ProcessState == nil {
				t.Fatal("worker was not reaped before returning")
			}
			if result.PayloadVersion != PayloadVersion || result.Environment != Environment {
				t.Fatal("worker changed runtime identity")
			}
			again := p.resolve()
			if launches != 1 || again.State != result.State || again.Elapsed != result.Elapsed || again.token != result.token {
				t.Fatal("worker result was not immutable")
			}
			if tc.state == StateReady {
				if result.token != workerResponseForTest().Token {
					t.Fatal("private token lost")
				}
			} else {
				if result.token != "" {
					t.Fatal("failed worker published token")
				}
				if link, added := result.AttachToURL("https://example.com/login"); added || link != "https://example.com/login" {
					t.Fatal("worker failure changed login URL")
				}
				if header, ok := result.HeaderValue(); ok || header != "" {
					t.Fatal("worker failure published a runtime header")
				}
			}
		})
	}
}

func TestCrossPlatformCoverageRuntimeWorkerProtocol(t *testing.T) {
	for _, raw := range []string{
		``, `null`, `{}`, `{"state":"ready","token":""}`,
		`{"state":"ready","token":"bad\nvalue"}`,
		`{"state":"ready","token":"valid","error_category":"load_failed"}`,
		`{"state":"ready","token":"valid","callback_code":0}`,
		`{"state":"error","token":"private","error_category":"load_failed"}`,
		`{"state":"error","error_category":"untrusted native error text"}`,
		`{"state":"ready","token":"valid","unknown":true}`,
		`{"state":"ready","token":"valid"} {}`,
	} {
		result := decodeWorkerResult([]byte(raw), Result{State: StateError})
		if result.State != StateError || result.ErrorCategory != "invalid_worker_result" || result.token != "" {
			t.Fatal("invalid response accepted")
		}
	}
	callbackCode := int32(42)
	for _, response := range []workerResult{
		workerResponseForTest(),
		{State: StateUnavailable, ErrorCategory: "payload_unavailable"},
		{State: StateTimeout, ErrorCategory: "initialization_timeout"},
		{State: StateError, ErrorCategory: "callback_failed", CallbackCode: &callbackCode},
	} {
		raw, _ := json.Marshal(response)
		result := decodeWorkerResult(raw, Result{State: StateError})
		if result.State != response.State || result.ErrorCategory != response.ErrorCategory || result.token != response.Token {
			t.Fatal("valid response lost")
		}
	}
	var output boundedWorkerOutput
	_, _ = output.Write(bytes.Repeat([]byte{'x'}, maxWorkerBytes))
	if output.overflow {
		t.Fatal("exact limit rejected")
	}
	if n, err := output.Write([]byte("overflow")); err != nil || n != len("overflow") || !output.overflow || output.buffer.Len() != maxWorkerBytes {
		t.Fatal("unbounded worker output")
	}
}

func TestCrossPlatformCoverageRuntimeWorkerDispatchAndLaunchFailure(t *testing.T) {
	for _, args := range [][]string{nil, {"version"}, {runtimeWorkerArgument, "version"}} {
		if handled, _ := RunWorker(args, io.Discard); handled {
			t.Fatal("worker accepted a public or mixed invocation")
		}
	}
	p := newDefaultProvider()
	if p.worker == nil || p.start != nil {
		t.Fatal("production Linux provider still initializes native code in parent")
	}
	testseam.Swap(t, &osExecutable, func() (string, error) { return "", os.ErrNotExist })
	if result := resolveInWorker(time.Second); result.ErrorCategory != "worker_failed" {
		t.Fatal("executable lookup failure did not degrade")
	}
	testseam.Swap(t, &userCacheDir, func() (string, error) { return "", os.ErrNotExist })
	var response bytes.Buffer
	if handled, code := RunWorker([]string{runtimeWorkerArgument}, &response); !handled || code != 0 {
		t.Fatal("exact worker invocation was not handled")
	}
	result := decodeWorkerResult(response.Bytes(), Result{State: StateError})
	if result.State != StateUnavailable || result.ErrorCategory != "payload_unavailable" {
		t.Fatal("worker did not preserve payload unavailability")
	}
}
