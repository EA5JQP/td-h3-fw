package main

import (
	"bytes"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// calRadio is restartingRadio that knows CAL-STOCK, as td-h3-fw does; old makes it firmware that
// doesn't (stock, or td-h3-fw before it), which stays silent.
func calRadio(t *testing.T, mem []byte, old bool) *fake {
	f, _ := cloneRadio(t, mem)
	inner, hit, gone := f.reply, false, false
	f.reply = func(w []byte) []byte {
		switch {
		case gone:
			return nil
		case string(w) == "CAL-STOCK":
			if old {
				return nil
			}
			copy(mem[0x1F50:], stockCal[:])
			copy(mem[0x1FF0:], stockMark[:])
			hit = true
			return []byte{6}
		}
		gone = string(w) == "E" && hit
		return inner(w)
	}
	return f
}

// standardMem is a memory with TIDRADIO's standard table; table changes it.
func standardMem(change func(m []byte)) []byte {
	m := seededEEPROM()
	copy(m[0x1F50:], stockCal[:])
	copy(m[0x1FF0:], stockMark[:])
	if change != nil {
		change(m)
	}
	return m
}

func sent(f *fake, s string) (n int) {
	for _, w := range f.sent {
		if string(w) == s {
			n++
		}
	}
	return n
}

func TestCheckCal(t *testing.T) {
	ramp := func(m []byte) { // another firmware's 256-byte power table over it: a rising ramp
		for i := range 0x100 {
			m[0x1F00+i] = byte(i * 3 / 5)
		}
	}
	for name, c := range map[string]struct {
		change func(m []byte)
		want   calKind
	}{
		"standard":                            {nil, calStandard},
		"standard, the unused row differs":    {func(m []byte) { m[0x1F7E], m[0x1F7F] = 0xFF, 0xFF }, calStandard},
		"tuned, or changed: can't tell":       {func(m []byte) { m[0x1F51]++ }, calOther},
		"another plausible table":             {func(m []byte) { copy(m[0x1F50:], bytes.Repeat([]byte{44}, 14)) }, calOther},
		"marker gone, table there":            {func(m []byte) { m[0x1FF0] = 0xFF }, calBroken},
		"blank":                               {func(m []byte) { copy(m[0x1F50:], bytes.Repeat([]byte{0xFF}, 48)) }, calBroken},
		"zeros":                               {func(m []byte) { copy(m[0x1F50:], make([]byte, 48)) }, calBroken},
		"LOW above HIGH":                      {func(m []byte) { m[0x1F55], m[0x1F65] = 130, 40 }, calBroken},
		"a ramp":                              {ramp, calBroken},
		"a ramp with TIDRADIO's marker":       {func(m []byte) { ramp(m); m[0x1FF0] = 0x85 }, calBroken},
		"another firmware's tables' own mark": {func(m []byte) { m[0x1F51]++; m[0x1E00], m[0x1F00] = 0x57, 0xD1 }, calBroken},
	} {
		if got, why := checkCal(standardMem(c.change)); got != c.want || (got != calStandard) != (why != "") {
			t.Errorf("%s: %v %q, want %v", name, got, why, c.want)
		}
	}
}

// Real backups, when this checkout has them (they are never in git): every one is a radio only ever
// run on TIDRADIO's firmware and ours.
func TestCheckCalOnRealBackups(t *testing.T) {
	dir := os.Getenv("TDH3_BACKUPS")
	if dir == "" {
		t.Skip("TDH3_BACKUPS isn't set")
	}
	files, _ := filepath.Glob(filepath.Join(dir, "*.bin"))
	if len(files) == 0 {
		t.Fatal("none there")
	}
	for _, f := range files {
		mem, err := loadImage(f)
		must(t, err)
		if k, why := checkCal(mem); k != calStandard {
			t.Errorf("%s: %v %s", filepath.Base(f), k, why)
		}
	}
	t.Log(len(files), "backups")
}

func runCal(t *testing.T, mem []byte, old, replace bool) (*fake, string, error) {
	t.Helper()
	inTemp(t)
	f := calRadio(t, mem, old)
	openFake(t, f)
	var buf bytes.Buffer
	was := out
	out = &buf
	defer func() { out = was }()
	err := runCalReset("/dev/fake", replace, false)
	return f, buf.String(), err
}

func TestCalResetLoadsTheStandardTable(t *testing.T) {
	mem := standardMem(func(m []byte) { m[0x1FF0] = 0x2D; copy(m[0x1F50:], bytes.Repeat([]byte{0x2D}, 48)) })
	before := bytes.Clone(mem)
	f, said, err := runCal(t, mem, false, false)
	must(t, err)
	want := bytes.Clone(before)
	copy(want[0x1F50:], stockCal[:])
	copy(want[0x1FF0:], stockMark[:])
	if !bytes.Equal(mem, want) || sent(f, "CAL-STOCK") != 1 {
		t.Fatal("not exactly the table and its marker")
	}
	for _, w := range f.sent {
		if w[0] == 'W' {
			t.Fatalf("an ordinary write went out: % X", w[:4])
		}
	}
	b := backupsOnDisk(t)
	if len(b) != 1 {
		t.Fatalf("backups %v", b)
	}
	if saved, err := loadImage(b[0]); err != nil || !bytes.Equal(saved, before) {
		t.Fatal("the backup isn't the memory as it was", err)
	}
	if !strings.Contains(said, "power meter") {
		t.Errorf("no word about a power meter:\n%s", said)
	}
}

func TestCalResetLeavesAWorkingCalibration(t *testing.T) {
	f, _, err := runCal(t, standardMem(nil), false, true)
	if err != nil || sent(f, "CAL-STOCK") != 0 {
		t.Fatalf("standard already: %v, sent %d", err, sent(f, "CAL-STOCK"))
	}
	odd := func() []byte { return standardMem(func(m []byte) { m[0x1F51]++ }) }
	f, _, err = runCal(t, odd(), false, false)
	if err == nil || !strings.Contains(err.Error(), "--replace") || sent(f, "CAL-STOCK") != 0 {
		t.Fatalf("a table that may be the radio's own: %v", err)
	}
	mem := odd()
	if _, _, err = runCal(t, mem, false, true); err != nil || mem[0x1F51] != stockCal[1] {
		t.Fatalf("--replace: %v", err)
	}
}

func TestCalResetOnFirmwareWithoutIt(t *testing.T) {
	mem := standardMem(func(m []byte) { m[0x1FF0] = 0xFF })
	before := bytes.Clone(mem)
	_, _, err := runCal(t, mem, true, false)
	if err == nil || !strings.Contains(err.Error(), "tdh3 flash") || !bytes.Equal(mem, before) {
		t.Fatalf("%v", err)
	}
}

// TIDRADIO's firmware takes the backup, then answers no second session, or goes quiet at a message it
// doesn't know. Neither is "part-way, run it again": the way out is newer firmware.
func TestCalResetOnFirmwareThatGoesQuiet(t *testing.T) {
	for _, at := range []string{"E", "CAL-STOCK"} {
		inTemp(t)
		mem := standardMem(func(m []byte) { m[0x1FF0] = 0xFF })
		before := bytes.Clone(mem)
		f, _ := cloneRadio(t, mem)
		inner, gone := f.reply, false
		f.reply = func(w []byte) []byte {
			gone = gone || string(w) == at
			if gone {
				return nil
			}
			return inner(w)
		}
		openFake(t, f)
		err := runCalReset("/dev/fake", false, false)
		if err == nil || !strings.Contains(err.Error(), "tdh3 flash") || strings.Contains(err.Error(), "part-way") || !bytes.Equal(mem, before) {
			t.Errorf("quiet after %s: %v", at, err)
		}
	}
}

// The generic write paths still refuse the calibration, whatever else calibration reset can do.
func TestNoOtherPathWritesTheCalibration(t *testing.T) {
	for _, a := range []int{0x1F40, 0x1F60, 0x1FE0, 0x1FF0} {
		if writable(a) == nil || resetWritable(a) == nil || setWritable(a) == nil {
			t.Errorf("%04X accepted", a)
		}
	}
}
