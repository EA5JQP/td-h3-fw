package main

import (
	"bytes"
	"strings"
	"testing"
)

// ownTable is a made-up TD-H8 calibration, the marker after it.
func ownTable() []byte {
	t := append(bytes.Repeat([]byte{30}, 16), bytes.Repeat([]byte{115}, 16)...)
	t[0], t[16] = 34, 120 // not flat: that is what another firmware's data looks like (checkCal)
	return append(append(t, bytes.Repeat([]byte{0xFF}, 16)...), 0x85, 0x58)
}

func setCal(mem, cal []byte) []byte {
	copy(mem[0x1F50:], cal[:48])
	copy(mem[0x1FF0:], cal[48:])
	return mem
}

// calOwnRadio is h8Radio that knows CAL-OWN and restarts at the E after it. how: "old" firmware stays silent,
// "bad" writes one byte wrong, "lost" goes quiet once it has written.
func calOwnRadio(t *testing.T, mem []byte, how string) (*fake, *[]int) {
	f, writes := h8Radio(t, mem)
	inner, hit, gone := f.reply, false, false
	f.reply = func(w []byte) []byte {
		if gone {
			return nil
		}
		if bytes.HasPrefix(w, []byte("CAL-")) {
			var sum byte
			for _, b := range w[7 : len(w)-1] {
				sum += b
			}
			if how == "old" || !bytes.HasPrefix(w, []byte("CAL-OWN")) || len(w) != 58 || sum != w[57] {
				return nil
			}
			setCal(mem, w[7:57])
			if how == "bad" {
				mem[0x1F58]++
			}
			hit, gone = true, how == "lost"
			return []byte{6}
		}
		gone = string(w) == "E" && hit
		return inner(w)
	}
	return f, writes
}

func runOwn(t *testing.T, mem, src []byte, ident, how string, replace bool) (f *fake, writes *[]int, said string, err error) {
	t.Helper()
	inTemp(t)
	must(t, saveNew("my.bin", []byte(ident), fromH8(src)))
	f, writes = calOwnRadio(t, mem, how)
	openH8(t, f)
	var buf bytes.Buffer
	was := out
	out = &buf
	defer func() { out = was }()
	err = runCalRestore("/dev/fake", "my.bin", replace, false)
	return f, writes, buf.String(), err
}

func calSent(f *fake) (n int) {
	for _, w := range f.sent {
		if bytes.HasPrefix(w, []byte("CAL-")) {
			n++
		}
	}
	return
}

const h8Ident = "P31183H8"

func TestCalRestorePutsALostTableBack(t *testing.T) {
	src := setCal(srcEEPROM(), ownTable())
	mem := setCal(seededEEPROM(), bytes.Repeat([]byte{0xFF}, 50))
	before := bytes.Clone(mem)
	f, writes, said, err := runOwn(t, mem, src, h8Ident, "", false)
	must(t, err)
	if want := setCal(bytes.Clone(before), ownTable()); !bytes.Equal(mem, want) || calSent(f) != 1 || len(*writes) != 0 {
		t.Fatalf("not exactly the table and its marker: sent %d, wrote %X", calSent(f), *writes)
	}
	b := backupsOnDisk(t)
	if len(b) != 1 {
		t.Fatalf("backups %v", b)
	}
	if saved, err := loadImage(b[0]); err != nil || !bytes.Equal(saved, fromH8(before)) {
		t.Fatal("the backup isn't the memory as it was", err)
	}
	if !strings.Contains(said, "checked") {
		t.Error(said)
	}
}

func TestCalRestoreOverATableThatWorks(t *testing.T) {
	src := setCal(srcEEPROM(), ownTable())
	mem := setCal(seededEEPROM(), ownTable())
	f, _, _, err := runOwn(t, mem, src, h8Ident, "", true)
	if err != nil || calSent(f) != 0 {
		t.Fatalf("the same already: %v, sent %d", err, calSent(f))
	}
	mem[0x1F58] = 26
	f, _, said, err := runOwn(t, mem, src, h8Ident, "", false)
	if err == nil || !strings.Contains(err.Error(), "--replace") || calSent(f) != 0 || mem[0x1F58] != 26 {
		t.Fatalf("no --replace: %v", err)
	}
	if !strings.Contains(said, "430-439 MHz: 26 -> 30") || strings.Count(said, "->") != 1 {
		t.Errorf("doesn't say what differs:\n%s", said)
	}
	if _, _, _, err = runOwn(t, mem, src, h8Ident, "", true); err != nil || mem[0x1F58] != 30 {
		t.Fatalf("--replace: %v", err)
	}
}

func TestCalRestoreRefusesTheFile(t *testing.T) {
	for name, c := range map[string]struct {
		cal   []byte
		ident string
		want  string
	}{
		"a TD-H3's backup":  {ownTable(), "P31183\xff\xff", "TD-H8 only"},
		"no calibration":    {bytes.Repeat([]byte{0xFF}, 50), h8Ident, "older backup"},
		"the TD-H3's table": {append(bytes.Clone(stockCal[:]), stockMark[:]...), h8Ident, "more power"},
	} {
		mem := setCal(seededEEPROM(), bytes.Repeat([]byte{0xFF}, 50))
		f, _, _, err := runOwn(t, mem, setCal(srcEEPROM(), c.cal), c.ident, "", true)
		if err == nil || !strings.Contains(err.Error(), c.want) || len(f.sent) != 0 {
			t.Errorf("%s: %v, sent %d", name, err, len(f.sent))
		}
	}
}

func TestCalRestoreRefusesATDH3(t *testing.T) {
	inTemp(t)
	must(t, saveNew("my.bin", []byte(h8Ident), fromH8(setCal(srcEEPROM(), ownTable()))))
	f := calRadio(t, standardMem(func(m []byte) { m[0x1FF0] = 0xFF }), false)
	openFake(t, f)
	if err := runCalRestore("/dev/fake", "my.bin", true, false); err == nil || !strings.Contains(err.Error(), "TD-H3") || calSent(f) != 0 {
		t.Fatal(err)
	}
}

func TestCalRestoreThatDoesntTake(t *testing.T) {
	for how, want := range map[string]string{"old": "nothing was written", "bad": "didn't read back right", "lost": "couldn't be read back"} {
		mem := setCal(seededEEPROM(), bytes.Repeat([]byte{0xFF}, 50))
		if _, _, _, err := runOwn(t, mem, setCal(srcEEPROM(), ownTable()), h8Ident, how, false); err == nil || !strings.Contains(err.Error(), want) {
			t.Errorf("%s: %v", how, err)
		}
	}
}

// The segments' names against the firmware's lookup.
func TestCalSegments(t *testing.T) {
	src := fwSource(t, "radio.c")
	for _, s := range []string{"m >= 136 && m < 176", "m >= 200 && m < 350", "seg = 13;", "m >= 350 && m < 600", "seg += 5;", "seg = 7;"} {
		if !strings.Contains(src, s) {
			t.Errorf("tx_duty has no %q: check calSegs", s)
		}
	}
}
