// Copyright 2026 Alibaba Group
// Licensed under the Apache License, Version 2.0 (the "License");

package auth

import (
	"context"
	"crypto/tls"
	"errors"
	"io"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
	"time"

	"github.com/DingTalk-Real-AI/dingtalk-workspace-cli/internal/logging"
)

func TestRefreshDiagnosticDistinguishesObservedFailureCauses(t *testing.T) {
	for _, tc := range []struct {
		name   string
		err    error
		stage  string
		reason string
	}{
		{"dns timeout", &net.DNSError{IsTimeout: true}, "http_request", "client_dns_timeout"},
		{"dns failure", &net.DNSError{IsNotFound: true}, "http_request", "client_dns_failure"},
		{"connect refused", &net.OpError{Op: "dial", Err: syscall.ECONNREFUSED}, "http_request", "client_connection_refused"},
		{"network unreachable", syscall.ENETUNREACH, "http_request", "client_network_unreachable"},
		{"tls certificate", &tls.CertificateVerificationError{Err: errors.New("secret certificate detail")}, "http_request", "client_tls_certificate_failure"},
		{"local timeout", context.DeadlineExceeded, "http_request", "client_timeout"},
		{"cancel", context.Canceled, "acquire_lock", "client_canceled"},
		{"server timeout", &HTTPStatusError{StatusCode: 504}, "http_request", "gateway_timeout"},
		{"rate limit", &HTTPStatusError{StatusCode: 429}, "http_request", "rate_limited"},
		{"401 is not expiry", &HTTPStatusError{StatusCode: 401}, "http_request", "server_auth_rejected"},
		{"local expiry", errors.New("expired"), "refresh_expiry", "local_refresh_token_expired_or_missing"},
		{"disk full", syscall.ENOSPC, "save_token", "local_disk_full"},
		{"save failure", errors.New("secret path"), "save_token", "local_save_token_failure"},
		{"read interrupted", io.ErrUnexpectedEOF, "http_request", "response_interrupted"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			reason, _ := refreshDiagnosticReason(tc.err, tc.stage)
			if reason != tc.reason {
				t.Fatalf("reason = %q, want %q", reason, tc.reason)
			}
		})
	}
}

func TestRefreshDiagnosticsReachFileWithoutProviderLoggerAndNeverCopyResponseText(t *testing.T) {
	dir := t.TempDir()
	file := logging.Setup(dir)
	logging.SetDiagnosticLogger(file.Logger)
	t.Cleanup(func() { logging.SetDiagnosticLogger(nil); _ = file.Close() })
	const secret = "do-not-log-credentials"
	provider := &OAuthProvider{httpClient: &http.Client{Transport: postJSONRoundTripFunc(func(req *http.Request) (*http.Response, error) {
		if len(req.Header.Get("EagleEye-TraceId")) != 32 {
			t.Error("missing correlation ID")
		}
		body := `{"refreshToken":"` + secret + `","errorCode":"invalid_grant","errorMsg":"` + secret + `"}`
		return &http.Response{StatusCode: 504, Body: io.NopCloser(strings.NewReader(body)), Header: make(http.Header)}, nil
	})}}
	_, err := provider.postJSON(context.Background(), "https://oauth.test/token", map[string]string{
		"grantType": "refresh_token", "refreshToken": secret,
	})
	if err == nil {
		t.Fatal("expected HTTP failure")
	}
	data, readErr := os.ReadFile(filepath.Join(dir, "logs", "dws.log"))
	if readErr != nil {
		t.Fatal(readErr)
	}
	for _, want := range []string{`"http_status":504`, `"business_code":"invalid_grant"`, `"reason":"gateway_timeout"`, `"refresh_id":`, `"network_phase":`} {
		if !strings.Contains(string(data), want) {
			t.Errorf("missing diagnostic %s: %s", want, data)
		}
	}
	if strings.Contains(string(data), secret) {
		t.Fatal("credential or raw response text leaked to diagnostic file")
	}
}

func TestRefreshDiagnosticsRecordLocalExpiryWithoutTokenMaterial(t *testing.T) {
	dir := t.TempDir()
	file := logging.Setup(dir)
	logging.SetDiagnosticLogger(file.Logger)
	t.Cleanup(func() { logging.SetDiagnosticLogger(nil); _ = file.Close() })
	_, diagnostic := beginRefreshDiagnostic(context.Background(), "access_token_expiry")
	diagnostic.stage = "refresh_expiry"
	diagnostic.token(&TokenData{RefreshToken: "private-refresh", RefreshExpAt: time.Now().Add(-time.Hour)})
	diagnostic.record("auth.refresh.failed", errors.New("private-refresh"))
	data, err := os.ReadFile(filepath.Join(dir, "logs", "dws.log"))
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(data), `"refresh_local_state":"expired"`) {
		t.Fatal("expiry evidence missing")
	}
	if strings.Contains(string(data), "private-refresh") {
		t.Fatal("token or error text leaked")
	}
}
