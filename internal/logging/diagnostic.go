// Copyright 2026 Alibaba Group
// Licensed under the Apache License, Version 2.0 (the "License");

package logging

import (
	"log/slog"
	"sync/atomic"
)

var diagnosticLogger atomic.Pointer[slog.Logger]

// SetDiagnosticLogger selects the existing file-only diagnostic sink. It shares
// the root logger's writer and lifecycle; it must not open another rotating file.
func SetDiagnosticLogger(logger *slog.Logger) { diagnosticLogger.Store(logger) }

// Diagnostic writes even when a provider deliberately suppresses interactive
// logging. Normal CLI execution installs the dws.log sink before authentication.
func Diagnostic(message string, args ...any) {
	if logger := diagnosticLogger.Load(); logger != nil {
		logger.Info(message, args...)
	}
}
