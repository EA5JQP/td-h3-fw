package main

import (
	"bytes"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/charmbracelet/x/ansi"
)

// started runs the check a start makes, against a server whose latest release is v9.9.9. It returns
// what was shown, whether the new flasher was put in place and run, and what startUpdate said.
func started(t *testing.T, cur string, api http.HandlerFunc, install, flash error) (shown string, installed, ran, done bool, err error) {
	t.Helper()
	srv := serveRelease(t, nil)
	if api != nil {
		srv = httptest.NewServer(api)
		t.Cleanup(srv.Close)
	}
	var b bytes.Buffer
	oldAPI, oldOut, oldInstall, oldRun, oldWait := releaseAPI, out, installFlasher, runFlasher, checkWait
	defer func() {
		releaseAPI, out, installFlasher, runFlasher, checkWait = oldAPI, oldOut, oldInstall, oldRun, oldWait
	}()
	releaseAPI, out, checkWait = srv.URL+"/latest", &b, 200*time.Millisecond
	installFlasher = func(c *http.Client, r *ghRelease, on func(float64)) (string, error) {
		installed = true
		if r.Tag != "v9.9.9" {
			t.Errorf("installing %s", r.Tag)
		}
		on(0.5)
		if install == nil {
			on(1)
		}
		return "/x/tdh3", install
	}
	runFlasher = func(exe, port string, rx bool) error {
		ran = true
		if exe != "/x/tdh3" || port != "COM4" || !rx {
			t.Errorf("ran %q %q rx=%v", exe, port, rx)
		}
		return flash
	}
	done, err = startUpdate(cur, "COM4", true)
	return ansi.Strip(b.String()), installed, ran, done, err
}

// A newer release: one line with a bar, no question, then the new flasher flashes.
func TestStartUpdatesItself(t *testing.T) {
	shown, installed, ran, done, err := started(t, "0.71.1", nil, nil, nil)
	if !installed || !ran || !done || err != nil {
		t.Fatalf("installed %v ran %v done %v err %v", installed, ran, done, err)
	}
	if !strings.Contains(shown, "Updating to 9.9.9") || !strings.Contains(shown, "50%") || !strings.Contains(shown, "100%") {
		t.Errorf("no line with a bar: %q", shown)
	}
	if strings.Contains(shown, "?") || strings.Count(shown, "\n") > 2 { // the check's line in a log, then the bar's
		t.Errorf("more than one line, or a question: %q", shown)
	}
}

// Nothing to update to: the flash goes on as if there had been no check.
func TestStartGoesOn(t *testing.T) {
	status := func(code int, body string) http.HandlerFunc {
		return func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(code); w.Write([]byte(body)) }
	}
	for name, c := range map[string]struct {
		cur string
		api http.HandlerFunc
	}{
		"newest already":     {"9.9.9", nil},
		"newer than release": {"10.0.0", nil},
		"a test build":       {"0.71.1-3", nil},
		"built from source":  {"", nil},
		"GitHub refuses":     {"0.71.1", status(403, "rate limit")},
		"a login page":       {"0.71.1", status(200, "<html>sign in to the hotel wifi")},
		"no answer": {"0.71.1", func(w http.ResponseWriter, r *http.Request) {
			select {
			case <-r.Context().Done():
			case <-time.After(3 * time.Second):
			}
		}},
	} {
		start := time.Now()
		shown, installed, ran, done, err := started(t, c.cur, c.api, nil, nil)
		if installed || ran || done || err != nil || strings.Contains(shown, "9.9.9") {
			t.Errorf("%s: installed %v ran %v done %v err %v shown %q", name, installed, ran, done, err, shown)
		}
		if d := time.Since(start); d > 2*time.Second {
			t.Errorf("%s held the start up for %s", name, d)
		}
	}
}

// The flasher an update just started never updates again, or a release whose flasher calls itself
// older than its tag would do so forever.
func TestStartUpdatesOnlyOnce(t *testing.T) {
	t.Setenv(updatedEnv, "1")
	if _, installed, ran, done, err := started(t, "0.71.1", nil, nil, nil); installed || ran || done || err != nil {
		t.Fatalf("installed %v ran %v done %v err %v", installed, ran, done, err)
	}
}

// A download cut off or refused, or a folder it can't write to: say so, flash the version it has.
func TestStartUpdateFailedGoesOn(t *testing.T) {
	shown, _, ran, done, err := started(t, "0.71.1", nil, errors.New("download tdh3.exe: cut off"), nil)
	if ran || done || err != nil {
		t.Fatalf("ran %v done %v err %v", ran, done, err)
	}
	if !strings.Contains(shown, "cut off") || !strings.Contains(shown, "flashing v0.71.1") {
		t.Errorf("doesn't say what happened: %q", shown)
	}
}

// The new flasher ran but its flash failed: its error, and no second flash by this one.
func TestStartFlashFailed(t *testing.T) {
	fail := errors.New("flashing didn't finish: run tdh3 flash to try again")
	if _, _, ran, done, err := started(t, "0.71.1", nil, nil, fail); !ran || !done || err != fail {
		t.Fatalf("ran %v done %v err %v", ran, done, err)
	}
}

// The bar follows the bytes as they come, and ends full.
func TestGetProgress(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Length", "200000")
		w.Write(make([]byte, 200000))
	}))
	defer srv.Close()
	var seen []float64
	b, err := get(web, srv.URL, func(f float64) { seen = append(seen, f) })
	if err != nil || len(b) != 200000 || len(seen) < 2 || seen[0] >= 1 || seen[len(seen)-1] != 1 {
		t.Fatalf("%d bytes, err %v, progress %v", len(b), err, seen)
	}
}
