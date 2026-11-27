//go:build !linux || openharmony

package runtimecontext

import "io"

func newDefaultProvider() *provider {
	return newProvider(startNative, resolveLibraryPath, defaultTimeout)
}

// RunWorker is reserved for Linux's isolated UMID initialization.
func RunWorker([]string, io.Writer) (bool, int) { return false, 0 }
