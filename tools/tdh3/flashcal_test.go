package main

import (
	"bytes"
	"errors"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/charmbracelet/x/ansi"
)

// keepCal runs keepCalibration on a radio holding mem (nil: it doesn't answer) and returns what it
// said and whether it waited for Enter.
func keepCal(t *testing.T, mem []byte, st radioState, ask bool) (said string, read, asked bool, err error) {
	t.Helper()
	f := &fake{reply: func([]byte) []byte { return nil }}
	if mem != nil {
		f, _ = cloneRadio(t, mem)
	}
	openFake(t, f)
	var buf bytes.Buffer
	was, wasKeys := out, keysOn
	out, keysOn = &buf, ask
	defer func() { out, keysOn = was, wasKeys }()
	for len(enterKey) > 0 {
		<-enterKey
	}
	done := make(chan struct{})
	go func() { read, err = keepCalibration("/dev/fake", st, ask, nil); close(done) }()
	for {
		select {
		case <-done:
			for _, w := range f.sent {
				if w[0] == 'W' || string(w) == "CAL-STOCK" {
					t.Fatalf("the flasher wrote to the radio's memory: % X", w[:4])
				}
			}
			return ansi.Strip(buf.String()), read, asked, err
		case <-time.After(150 * time.Millisecond):
			if ask {
				asked = true
				select {
				case enterKey <- struct{}{}:
				default:
				}
			}
		}
	}
}

func TestFlashSavesTheStandardCalibration(t *testing.T) {
	inTemp(t)
	mem := standardMem(nil)
	said, read, asked, err := keepCal(t, mem, radioState{}, true)
	must(t, err)
	b := backupsOnDisk(t)
	if !read || asked || len(b) != 1 || !strings.Contains(said, b[0]) || !strings.Contains(said, "TIDRADIO's standard") {
		t.Fatalf("read %v asked %v backups %v\n%s", read, asked, b, said)
	}
	if saved, err := loadImage(b[0]); err != nil || !bytes.Equal(saved, mem) {
		t.Fatal("the backup isn't the radio's memory", err)
	}
}

// A table that isn't the standard one is never called TIDRADIO's: a warning, and a wait.
func TestFlashWarnsAboutACalibrationThatIsNotStandard(t *testing.T) {
	for name, c := range map[string]struct {
		change func(m []byte)
		say    string
	}{
		"broken":     {func(m []byte) { m[0x1FF0] = 0x2D }, "No backup? After the flash: tdh3 calibration reset"},
		"can't tell": {func(m []byte) { m[0x1F51]++ }, "can't tell"},
	} {
		inTemp(t)
		said, _, asked, err := keepCal(t, standardMem(c.change), radioState{}, true)
		must(t, err)
		if !asked || !strings.Contains(said, c.say) || !strings.Contains(said, "older backup") || strings.Contains(said, "[ok] calibration") {
			t.Errorf("%s: asked %v\n%s", name, asked, said)
		}
		if len(backupsOnDisk(t)) != 1 {
			t.Errorf("%s: not saved", name)
		}
		for _, l := range strings.Split(said, "\n") { // beside the picture a longer line is cut
			if len([]rune(strings.TrimSpace(l))) > 56 {
				t.Errorf("%s: %d wide: %q", name, len([]rune(l)), l)
			}
		}
		if _, _, asked, err = keepCal(t, standardMem(c.change), radioState{}, false); asked || err != nil { // --yes
			t.Errorf("%s: a script was asked, or stopped: %v", name, err)
		}
	}
}

func TestFlashSaysWhenItCannotRead(t *testing.T) {
	inTemp(t)
	for want, st := range map[string]radioState{
		"in flash mode":       {inFlash: true},
		"REMOTE is on":        {running: true},
		"radio didn't answer": {},
	} {
		start := time.Now()
		said, read, asked, err := keepCal(t, nil, st, true)
		if err != nil || read || asked || !strings.Contains(said, "calibration not saved") || !strings.Contains(said, want) {
			t.Errorf("%s: read %v asked %v %v\n%s", want, read, asked, err, said)
		}
		if d := time.Since(start); d > 2*time.Second {
			t.Errorf("%s: took %v", want, d)
		}
	}
	if b := backupsOnDisk(t); len(b) != 0 {
		t.Errorf("saved %v", b)
	}
}

// Read but not saved (a full or read-only disk): the flash stops.
func TestFlashStopsWhenTheBackupCannotBeSaved(t *testing.T) {
	inTemp(t)
	must(t, os.WriteFile(backupDir, nil, 0o644)) // a file where the folder goes
	if _, _, _, err := keepCal(t, standardMem(nil), radioState{}, true); err == nil || !strings.Contains(err.Error(), "nothing was flashed") {
		t.Fatalf("%v", err)
	}
}

// A script waits for the radio as long as it takes: TIDRADIO's firmware answers only PC LINK's
// protocol, so it's looked for between the waits, and saved once.
func TestFindForScriptSavesOnceThenWaitsForFlashMode(t *testing.T) {
	looks, saves := 0, 0
	find := func() (string, bool) { looks++; return "", looks == 4 }
	ver, inFlash, saved, err := waitAndSave(find, func() (bool, error) { saves++; return saves == 2, nil })
	if err != nil || ver != "" || !inFlash || !saved || looks != 4 || saves != 2 {
		t.Fatalf("%q %v %v, %d looks, %d saves", ver, inFlash, err, looks, saves)
	}
	_, _, _, err = waitAndSave(func() (string, bool) { return "", false }, func() (bool, error) { return false, errors.New("disk") })
	if err == nil {
		t.Fatal("an unsaved backup didn't stop it")
	}
}

// While a script waits, silence says nothing (it would every few seconds); an answer does, once.
func TestFlashScriptWaitIsQuietUntilTheRadioAnswers(t *testing.T) {
	inTemp(t)
	var buf bytes.Buffer
	was := out
	out = &buf
	defer func() { out = was }()
	answered := 0
	w := &waiting{func() { answered++ }}
	openFake(t, &fake{reply: func([]byte) []byte { return nil }})
	if read, err := keepCalibration("/dev/fake", radioState{}, false, w); read || err != nil || buf.Len() != 0 || answered != 0 {
		t.Fatalf("%v %v said %q", read, err, buf.String())
	}
	f, _ := cloneRadio(t, standardMem(nil))
	openFake(t, f)
	if read, err := keepCalibration("/dev/fake", radioState{}, false, w); !read || err != nil || answered != 1 || !strings.Contains(buf.String(), "saved: ") {
		t.Fatalf("%v %v said %q", read, err, buf.String())
	}
}

// Other firmware takes the hello's bytes for its own commands, so a script stops asking after a few.
func TestFlashScriptStopsAskingAfterAFewLooks(t *testing.T) {
	looks, saves := 0, 0
	find := func() (string, bool) { looks++; return "", looks == 20 }
	_, _, saved, err := waitAndSave(find, func() (bool, error) { saves++; return false, nil })
	if err != nil || saved || saves != 3 {
		t.Fatalf("saved %v %v after %d tries", saved, err, saves)
	}
}
