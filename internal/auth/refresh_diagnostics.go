// Copyright 2026 Alibaba Group
// Licensed under the Apache License, Version 2.0 (the "License");

package auth

import (
	"context"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptrace"
	"os"
	"strings"
	"sync"
	"syscall"
	"time"

	"github.com/DingTalk-Real-AI/dingtalk-workspace-cli/internal/logging"
	"github.com/google/uuid"
)

type refreshDiagnosticKey struct{}

// A refresh operation and all its HTTP attempts share an ID. Never store token
// values, profile names, response bodies or arbitrary error text in this record.
type refreshDiagnostic struct {
	id         string
	trigger    string
	started    time.Time
	stage      string
	source     string
	localState string
	attempt    int
}

func refreshStage(ctx context.Context, stage string) {
	if ctx == nil {
		return
	}
	if d, ok := ctx.Value(refreshDiagnosticKey{}).(*refreshDiagnostic); ok {
		d.stage = stage
	}
}

func beginRefreshDiagnostic(ctx context.Context, trigger string) (context.Context, *refreshDiagnostic) {
	if ctx == nil {
		ctx = context.Background()
	}
	if d, ok := ctx.Value(refreshDiagnosticKey{}).(*refreshDiagnostic); ok {
		return ctx, d
	}
	d := &refreshDiagnostic{id: uuid.NewString(), trigger: trigger, started: time.Now(), stage: "start"}
	return context.WithValue(ctx, refreshDiagnosticKey{}, d), d
}

func (d *refreshDiagnostic) record(event string, err error, fields ...any) {
	args := []any{"refresh_id", d.id, "trigger", d.trigger, "stage", d.stage,
		"trace_id", strings.ReplaceAll(d.id, "-", ""), "http_attempt", d.attempt,
		"source", d.source, "elapsed_ms", time.Since(d.started).Milliseconds()}
	if err != nil {
		reason, evidence := refreshDiagnosticReason(err, d.stage)
		if d.stage == "refresh_expiry" && d.localState != "" {
			reason, evidence = "local_refresh_token_"+d.localState, "local_token_metadata"
		}
		args = append(args, "reason", reason, "evidence", evidence,
			"failure_domain", refreshFailureDomain(reason),
			"retry_class", ClassifyRefreshFailure(err), "error_types", refreshErrorTypes(err))
		var operation *net.OpError
		if errors.As(err, &operation) {
			switch operation.Op {
			case "dial", "read", "write", "connect":
				args = append(args, "network_operation", operation.Op)
			}
		}
		var exchange *MCPTokenExchangeError
		if errors.As(err, &exchange) {
			args = append(args, "business_code", reviewedRefreshCode(exchange.Code),
				"business_code_sha256", fmt.Sprintf("%x", sha256.Sum256([]byte(exchange.Code))))
		}
	}
	logging.Diagnostic(event, append(args, fields...)...)
}

func (d *refreshDiagnostic) token(data *TokenData) {
	if data == nil {
		return
	}
	switch data.Source {
	case "mcp":
		d.source = "mcp"
	default:
		d.source = "direct"
	}
	localState := "valid"
	if data.RefreshToken == "" {
		localState = "missing"
	} else if data.RefreshExpAt.IsZero() {
		localState = "expiry_unknown"
	} else if !data.IsRefreshTokenValid() {
		localState = "expired"
	}
	d.localState = localState
	d.record("auth.refresh.credentials", nil, "refresh_local_state", localState, "expiry_evidence", "local_metadata",
		"access_token_present", data.AccessToken != "", "refresh_token_present", data.RefreshToken != "",
		"access_expires_at", data.ExpiresAt.UTC(), "refresh_expires_at", data.RefreshExpAt.UTC(),
		"refresh_valid_locally", data.IsRefreshTokenValid())
}

func refreshDiagnosticReason(err error, stage string) (string, string) {
	var status *HTTPStatusError
	if errors.As(err, &status) {
		switch status.StatusCode {
		case http.StatusGatewayTimeout:
			return "gateway_timeout", "http_504_not_proof_of_origin_network_failure"
		case http.StatusRequestTimeout:
			return "server_request_timeout", "http_408"
		case http.StatusTooManyRequests:
			return "rate_limited", "http_429"
		case http.StatusUnauthorized, http.StatusForbidden:
			return "server_auth_rejected", "http_status_alone_does_not_prove_token_expiry"
		default:
			return "http_failure", "http_status"
		}
	}
	if errors.Is(err, context.Canceled) {
		return "client_canceled", "context_canceled"
	}
	var dns *net.DNSError
	if errors.As(err, &dns) {
		if dns.IsTimeout {
			return "client_dns_timeout", "net_dns_error"
		}
		return "client_dns_failure", "net_dns_error"
	}
	var cert *tls.CertificateVerificationError
	var unknownCA x509.UnknownAuthorityError
	var hostname x509.HostnameError
	var invalidCert x509.CertificateInvalidError
	if errors.As(err, &cert) || errors.As(err, &unknownCA) || errors.As(err, &hostname) || errors.As(err, &invalidCert) {
		return "client_tls_certificate_failure", "tls_certificate_error"
	}
	var tlsHeader tls.RecordHeaderError
	if errors.As(err, &tlsHeader) {
		return "client_tls_protocol_failure", "tls_record_header_error"
	}
	if errors.Is(err, syscall.ECONNREFUSED) {
		return "client_connection_refused", "errno_connection_refused"
	}
	if errors.Is(err, syscall.ECONNRESET) || errors.Is(err, syscall.EPIPE) {
		return "connection_interrupted", "errno_connection_reset_or_broken_pipe"
	}
	if errors.Is(err, syscall.ENETUNREACH) || errors.Is(err, syscall.EHOSTUNREACH) {
		return "client_network_unreachable", "errno_network_or_host_unreachable"
	}
	if errors.Is(err, syscall.ENOSPC) {
		return "local_disk_full", "errno_no_space"
	}
	var netErr net.Error
	if errors.Is(err, context.DeadlineExceeded) || (errors.As(err, &netErr) && netErr.Timeout()) {
		return "client_timeout", "local_deadline_not_proof_of_server_timeout"
	}
	if errors.Is(err, io.ErrUnexpectedEOF) || errors.Is(err, io.EOF) {
		return "response_interrupted", "eof"
	}
	if netErr != nil {
		return "client_network_failure", "net_error_without_more_specific_cause"
	}
	if errors.Is(err, os.ErrPermission) {
		return "local_permission_denied", "filesystem_permission"
	}
	var exchange *MCPTokenExchangeError
	if errors.As(err, &exchange) {
		return "server_business_rejected", "structured_business_error_not_necessarily_expiry"
	}
	var syntax *json.SyntaxError
	var fieldType *json.UnmarshalTypeError
	if errors.As(err, &syntax) || errors.As(err, &fieldType) {
		return "invalid_response_format", "json_decode_error"
	}
	if stage == "refresh_expiry" {
		return "local_refresh_token_expired_or_missing", "local_token_metadata"
	}
	if stage == "credentials" || stage == "persistence_preflight" || stage == "save_token" || stage == "load_token" || stage == "acquire_lock" || stage == "input_validation" || stage == "load_client_secret" || stage == "validate_client_credentials" || stage == "create_request" {
		return "local_" + stage + "_failure", "local_operation"
	}
	if stage == "parse_response" {
		return "invalid_token_response", "token_response_validation"
	}
	return "unknown", "error_type_and_stage_only"
}

func refreshFailureDomain(reason string) string {
	switch {
	case strings.HasPrefix(reason, "local_"):
		return "local_state_or_storage"
	case strings.HasPrefix(reason, "client_"):
		return "client_observed_transport_or_cancellation"
	case strings.HasPrefix(reason, "server_"), reason == "gateway_timeout", reason == "rate_limited", reason == "http_failure":
		return "server_response"
	case reason == "connection_interrupted", reason == "response_interrupted":
		return "network_path_not_attributable_to_one_side"
	case strings.HasPrefix(reason, "invalid_"):
		return "response_validation"
	default:
		return "unknown"
	}
}

// Bounded traversal handles both ordinary wrapping and multi-cause errors.
// Error() strings may contain credentials, URLs or server-controlled text.
func refreshErrorTypes(err error) []string {
	var types []string
	pending := []error{err}
	for len(pending) > 0 && len(types) < 16 {
		current := pending[0]
		pending = pending[1:]
		if current == nil {
			continue
		}
		types = append(types, fmt.Sprintf("%T", current))
		if multi, ok := current.(interface{ Unwrap() []error }); ok {
			pending = append(pending, multi.Unwrap()...)
		} else if wrapped := errors.Unwrap(current); wrapped != nil {
			pending = append(pending, wrapped)
		}
	}
	return types
}

// HTTP trace callbacks may run concurrently, including after a failed request.
type refreshHTTPTrace struct {
	mu             sync.Mutex
	started        time.Time
	phase          string
	reused         bool
	dnsDone        bool
	tlsDone        bool
	firstByte      bool
	phaseStarted   time.Time
	phaseDurations map[string]int64
}

func newRefreshHTTPTrace() *refreshHTTPTrace {
	now := time.Now()
	return &refreshHTTPTrace{started: now, phaseStarted: now, phase: "connection_pool", phaseDurations: make(map[string]int64)}
}

func (t *refreshHTTPTrace) setPhaseLocked(phase string) {
	t.phaseDurations[t.phase] += time.Since(t.phaseStarted).Milliseconds()
	t.phaseStarted = time.Now()
	t.phase = phase
}

func (t *refreshHTTPTrace) trace() *httptrace.ClientTrace {
	set := func(phase string) { t.mu.Lock(); t.setPhaseLocked(phase); t.mu.Unlock() }
	return &httptrace.ClientTrace{
		DNSStart: func(httptrace.DNSStartInfo) { set("dns") },
		DNSDone: func(info httptrace.DNSDoneInfo) {
			t.mu.Lock()
			t.dnsDone = info.Err == nil
			t.mu.Unlock()
		},
		ConnectStart:      func(string, string) { set("connect") },
		TLSHandshakeStart: func() { set("tls_handshake") },
		TLSHandshakeDone: func(_ tls.ConnectionState, err error) {
			t.mu.Lock()
			t.tlsDone = err == nil
			t.mu.Unlock()
		},
		GotConn: func(info httptrace.GotConnInfo) {
			t.mu.Lock()
			t.reused = info.Reused
			t.setPhaseLocked("write_request")
			t.mu.Unlock()
		},
		WroteRequest: func(info httptrace.WroteRequestInfo) {
			if info.Err == nil {
				set("wait_response_headers")
			}
		},
		GotFirstResponseByte: func() {
			t.mu.Lock()
			t.firstByte = true
			t.setPhaseLocked("read_response")
			t.mu.Unlock()
		},
	}
}

func (t *refreshHTTPTrace) fields() []any {
	t.mu.Lock()
	defer t.mu.Unlock()
	durations := make(map[string]int64, len(t.phaseDurations)+1)
	for phase, elapsed := range t.phaseDurations {
		durations[phase] = elapsed
	}
	durations[t.phase] += time.Since(t.phaseStarted).Milliseconds()
	return []any{"network_phase", t.phase, "phase_elapsed_ms", durations, "request_elapsed_ms", time.Since(t.started).Milliseconds(),
		"connection_reused", t.reused, "dns_completed", t.dnsDone, "tls_completed", t.tlsDone,
		"first_response_byte", t.firstByte}
}

// No raw body or arbitrary server message is safe for this sink. Capture only
// reviewed business codes; all other codes remain explicitly unrecognized.
func refreshBusinessCode(body []byte) string {
	var data struct {
		Code      string `json:"code"`
		ErrorCode string `json:"errorCode"`
	}
	if json.Unmarshal(body, &data) != nil {
		return "unparseable_or_non_json"
	}
	code := data.ErrorCode
	if code == "" {
		code = data.Code
	}
	return reviewedRefreshCode(code)
}

func reviewedRefreshCode(code string) string {
	switch strings.TrimSpace(code) {
	case "":
		return "not_provided"
	case legacyMCPRefreshRejectedCode:
		return legacyMCPRefreshRejectedCode
	case "invalid_grant":
		return "invalid_grant"
	case "invalid_client":
		return "invalid_client"
	default:
		return "unrecognized_business_code"
	}
}
