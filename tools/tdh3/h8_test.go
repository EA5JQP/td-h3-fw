package main

import (
	"bytes"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"
)

// h8Radio is cloneRadio as a TD-H8: its hello, its own map (mem), and silence for the TD-H3's hello.
func h8Radio(t *testing.T, mem []byte) (*fake, *[]int) {
	f, writes := cloneRadio(t, mem)
	h3 := f.reply
	f.reply = func(w []byte) []byte {
		switch {
		case bytes.Equal(w, magic):
			return nil
		case bytes.Equal(w, magicH8):
			return []byte{6}
		}
		return h3(w)
	}
	return f, writes
}

func openH8(t *testing.T, f *fake) {
	openFake(t, f)
	openClone = func(string) (clonePort, error) { return &radioPort{clonePort: closer{f}}, nil }
}

func TestH8MapHasEveryByteOnce(t *testing.T) {
	var seen [eeSize]bool
	for a, p := range h8At {
		if p < 0 || p >= eeSize || seen[p] {
			t.Fatalf("%04X -> %04X", a, p)
		}
		seen[p] = true
	}
	for a, want := range map[int]int{0x0010: 0x0010, 0x0C7F: 0x0C7F, 0x0CD0: 0x0CD0, 0x0D40: 0x0D40, 0x0D48: 0x0D50, 0x0D40 + 8*198 + 7: 0x0D40 + 16*198 + 7,
		0x1900: 0x1A00, 0x1938: 0x1A38, 0x1943: 0x1B73, 0x1830: 0x1E30, 0x1E00: 0x1E00, 0x1F50: 0x1F50, 0x1FC0: 0x1FC0, 0x1FF0: 0x1FF0} {
		if h8At[a] != want {
			t.Errorf("%04X -> %04X, want %04X", a, h8At[a], want)
		}
	}
	mem := seededEEPROM()
	if !bytes.Equal(toH8(fromH8(mem)), mem) || !bytes.Equal(fromH8(toH8(mem)), mem) {
		t.Error("there and back is not the same")
	}
	for a := 0x1F50; a < 0x2000; a++ { // the calibration, the settings and stock's magic never move
		if h8At[a] != a {
			t.Fatalf("%04X moved", a)
		}
	}
}

// The map against the TD-H8's own header.
func TestH8MapMatchesTheFirmware(t *testing.T) {
	src := fwSource(t, "boards/td-h8.h")
	for name, a := range map[string]int{"EE_NAMES": nameBase, "EE_USED": usedBase, "EE_SCAN": scanBase, "EE_FMUSED": 0x1940, "EE_DTMF": dtmfAddr} {
		var want int
		for _, c := range strings.ToUpper(cut(t, src, `#define `+name+` +0x([0-9A-Fa-f]+)`)) {
			want = want<<4 | strings.IndexRune("0123456789ABCDEF", c)
		}
		if h8At[a] != want {
			t.Errorf("%s is %04X, tdh3 has %04X", name, want, h8At[a])
		}
	}
}

func TestH8Import(t *testing.T) {
	inTemp(t)
	seed := seededEEPROM()
	mem := bytes.Clone(seed)
	f, _ := h8Radio(t, mem)
	openH8(t, f)
	must(t, os.WriteFile("c.csv", []byte(threeRows), 0o644))
	res, err := parseCSV(strings.NewReader(threeRows))
	must(t, err)
	must(t, runImport("fake", "c.csv", false, false))

	want := bytes.Clone(seed)
	for _, c := range res.chans {
		r, n := c.record(), c.loc
		copy(want[0x10*n:], r[:])
		copy(want[0x0D40+16*(n-1):], nameBytes(c.name))
	}
	for a := range mem {
		bitmap := a >= 0x1A00 && a < 0x1A40
		if mem[a] != want[a] && !bitmap && !(a < 0x0C80 && a%16 >= 12) { // byte 12-15: patch keeps bits it doesn't know
			t.Errorf("%04X: %02X, want %02X", a, mem[a], want[a])
		}
	}
	for _, c := range res.chans {
		if !bitOn(mem, 0x1A00, c.loc) {
			t.Errorf("channel %d isn't marked in use", c.loc)
		}
	}
	bs := backupsOnDisk(t)
	if len(bs) != 1 || !strings.Contains(bs[0], "td-h8-") {
		t.Fatalf("backups %q", bs)
	}
	b, err := os.ReadFile(bs[0])
	must(t, err)
	if string(b[:8]) != "P31183H8" || !bytes.Equal(b[8:], seed) {
		t.Error("the backup isn't the radio's memory in its own order")
	}
	got, err := loadImage(bs[0])
	must(t, err)
	if !bytes.Equal(got, fromH8(seed)) {
		t.Error("the backup doesn't read back")
	}
}

func TestH8RestoreIsWholeAndKeepsTheCalibration(t *testing.T) {
	inTemp(t)
	old, now := seededEEPROM(), srcEEPROM()
	copy(now[0x1FF0:], old[0x1FF0:])
	old[cfgAddr], now[cfgAddr] = settingsMagics[0], settingsMagics[0]
	must(t, saveNew("my.bin", []byte("P31183H8"), fromH8(old)))
	mem := bytes.Clone(now)
	f, writes := h8Radio(t, mem)
	openH8(t, f)
	must(t, runWholeRestore("fake", "my.bin", false))
	if !bytes.Equal(mem[0x1F50:0x1F80], now[0x1F50:0x1F80]) {
		t.Error("the calibration changed")
	}
	a, b := fromH8(mem), fromH8(old)
	if d := diffMem(a, b); len(d) != 0 {
		t.Errorf("still differs: %v", d)
	}
	if len(*writes) == 0 {
		t.Error("nothing was written")
	}
}

func TestOneRadiosBackupIsRefusedOnTheOther(t *testing.T) {
	inTemp(t)
	mem := seededEEPROM()
	mem[cfgAddr] = settingsMagics[0]
	must(t, saveNew("h3.bin", []byte("P31183\xff\xff"), mem))
	must(t, saveNew("h8.bin", []byte("P31183H8"), fromH8(mem)))
	for _, h8 := range []bool{false, true} {
		live := srcEEPROM()
		live[0x1FF0] = 0x85
		seed := bytes.Clone(live)
		file := "h8.bin"
		f, writes := cloneRadio(t, live)
		openFake(t, f)
		if h8 {
			file = "h3.bin"
			f, writes = h8Radio(t, live)
			openH8(t, f)
		}
		for _, err := range []error{runWholeRestore("fake", file, false), runRestore("fake", file, false)} {
			if err == nil || !strings.Contains(err.Error(), "TD-H8") {
				t.Errorf("h8=%v: %v", h8, err)
			}
		}
		if len(*writes) != 0 || !bytes.Equal(live, seed) {
			t.Errorf("h8=%v: wrote %X", h8, *writes)
		}
	}
}

// Channels go from a TD-H3's backup into a TD-H8, each at its own addresses.
func TestCopyChannelsFromH3ToH8(t *testing.T) {
	inTemp(t)
	src := srcEEPROM()
	must(t, saveNew("h3.bin", []byte("P31183\xff\xff"), src))
	mem := seededEEPROM()
	f, _ := h8Radio(t, mem)
	openH8(t, f)
	must(t, runCopy("fake", "h3.bin", true, false))
	if !bytes.Equal(mem[0x10:0xC80], src[0x10:0xC80]) || !bytes.Equal(mem[0x1A00:0x1A18], src[0x1900:0x1918]) {
		t.Error("channels or the in-use bits differ")
	}
	for n := range maxChan {
		if !bytes.Equal(mem[0x0D40+16*n:][:8], src[0x0D40+8*n:][:8]) {
			t.Fatalf("name %d differs", n+1)
		}
		if !bytes.Equal(mem[0x0D48+16*n:][:8], seededEEPROM()[0x0D48+16*n:][:8]) {
			t.Fatalf("the 8 bytes after name %d changed", n+1)
		}
	}
}

// An answer to the hello before the last must not be taken for the last one's.
func TestLateAnswerDoesNotPickTheWrongRadio(t *testing.T) {
	n := 0
	f := &fake{}
	f.reply = func(w []byte) []byte {
		if n++; n == 1 { // the TD-H3's hello: a TD-H3 that answers late
			return nil
		}
		if n == 2 || bytes.Equal(w, magic) {
			return []byte{6}
		}
		return nil
	}
	r := &radioPort{clonePort: closer{f}}
	if !r.whichRadio(20) || r.h8 {
		t.Errorf("h8 = %v", r.h8)
	}
}

// The last session's ack, still unread, is no answer to the first hello.
func TestLeftoverAckDoesNotPickTheWrongRadio(t *testing.T) {
	f, _ := h8Radio(t, seededEEPROM())
	f.in.WriteByte(6)
	r := &radioPort{clonePort: closer{f}}
	if _, err := handshake(r); err != nil || !r.h8 {
		t.Errorf("h8 = %v, %v", r.h8, err)
	}
}

func TestH8Screen(t *testing.T) {
	sc := &screen{}
	must(t, sc.apply([]byte("f\x00\x00\x8c\x80\x00\x00t\x26\x17\x02\xff\xff\x00\x00145.500\x00t\x26\x52\x02\xff\xff\x00\x00446.000\x00t\x01\x0e\x01\x00\x00\xff\xffA\x00E")))
	if !sc.wide || !isHome(sc) || sc.freq() != "145.500" {
		t.Errorf("wide %v home %v freq %q", sc.wide, isHome(sc), sc.freq())
	}
	if v, ok := statusVersion([]byte("q145.500 -112 O S 7400 0.70.1 TD-H8\n")); !ok || v != "0.70.1 TD-H8" {
		t.Errorf("version %q", v)
	}
	if s := status("145.500 -112 O S 7400 0.70.1 TD-H8"); !strings.HasSuffix(s, "firmware 0.70.1 TD-H8") {
		t.Error(s)
	}
}

// The items the firmware hides, and every item's name for its number.
func TestH8MenuMatchesTheFirmware(t *testing.T) {
	src := fwSource(t, "main.c")
	enum := fields(cut(t, src, `(?s)enum \{ (M_SQL,.*?M_N) \};`))
	var hidden []int
	for _, e := range fields(cut(t, src, `hidden_items\[\] = \{(.*?)\};`)) {
		hidden = append(hidden, slices.Index(enum, e)+1)
	}
	if !slices.Equal(hidden, h8Hidden) {
		t.Errorf("the firmware hides %v, tdh3 has %v", hidden, h8Hidden)
	}
	for i, name := range strArrays(src)["mnames"] {
		if itemNumber(name) != i+1 || itemNumber(name+" 5 s") != i+1 {
			t.Errorf("%s is item %d, not %d", name, itemNumber(name), i+1)
		}
	}
}

func TestH8SettingItHasNoPartForIsRefused(t *testing.T) {
	inTemp(t)
	mem := seededEEPROM()
	mem[cfgAddr] = settingsMagics[0]
	f, writes := h8Radio(t, mem)
	openH8(t, f)
	if err := runSet("fake", "ATTENUATOR", "ON"); err == nil || !strings.Contains(err.Error(), "TD-H8 has no ATTENUATOR") || len(*writes) != 0 {
		t.Errorf("%v, wrote %X", err, *writes)
	}
}

func TestFlashKeyAndBoard(t *testing.T) {
	h3, h8 := []byte("\x02TD-H3\x00"), []byte("\x02TD-H8\x00")
	defer setFlashKey(h3)
	setFlashKey(h8)
	if !strings.Contains(holdKey(), "flashlight") {
		t.Error(holdKey())
	}
	setFlashKey(h3)
	if !strings.Contains(holdKey(), "hold PTT") {
		t.Error(holdKey())
	}
	if boardFits("0.70.1 TD-H8", h3) == nil || boardFits("0.70.1 TD-H8", h8) != nil || boardFits("0.70.1", h3) != nil || boardFits("", h8) != nil {
		t.Error("boardFits")
	}
	for _, name := range []string{"td-h3.bin", "td-h8.bin"} { // a built image, when there is one
		if b, err := os.ReadFile(filepath.Join("../../fw/build", name)); err == nil && h8Image(b) != slices.Contains([]string{"td-h8.bin"}, name) {
			t.Errorf("%s: h8Image %v", name, h8Image(b))
		}
	}
}

// The TD-H8 keeps its own power table: no TD-H3 one, no TD-H3 flasher, and no other radio's firmware.
func TestH8KeepsItsCalibration(t *testing.T) {
	inTemp(t)
	mem := seededEEPROM()
	mem[0x1FF0] = 0xFF // even with its own lost
	f, writes := h8Radio(t, mem)
	openH8(t, f)
	err := runCalReset("/dev/fake", true, false)
	if err == nil || !strings.Contains(err.Error(), "TD-H8") || len(*writes) != 0 {
		t.Errorf("%v, wrote %X", err, *writes)
	}
	for _, w := range f.sent {
		if string(w) == "CAL-STOCK" {
			t.Error("asked for the TD-H3's table")
		}
	}
}

func TestFlashChecksTheRadioItReads(t *testing.T) {
	h3, h8, stock := []byte("\x02\x00TD-H3\x000.71.1\x00"), []byte("\x02\x00TD-H8\x000.71.1\x00"), []byte("\x02stock")
	defer setFlashKey([]byte("\x02TD-H3\x00"))
	was := out
	defer func() { out = was }()
	for _, c := range []struct {
		name string
		img  []byte
		ok   bool
	}{{"TD-H8's", h8, true}, {"TD-H3's", h3, false}, {"TIDRADIO's", stock, true}} {
		inTemp(t)
		mem := seededEEPROM()
		mem[0x1FF0], mem[0x1FF1] = 0x85, 0x58
		for i := range 14 { // a table of its own
			mem[0x1F50+i], mem[0x1F60+i] = byte(30+i%3), byte(105+i%5)
		}
		f, writes := h8Radio(t, mem)
		openH8(t, f)
		var buf bytes.Buffer
		out = &buf
		setFlashKey(c.img)
		_, err := keepCalibration("/dev/fake", radioState{}, true, nil) // ask: its own table is no reason to wait for Enter
		if (err == nil) != c.ok || len(*writes) != 0 {
			t.Errorf("%s firmware on a TD-H8: %v, wrote %X", c.name, err, *writes)
		}
		if c.ok && !strings.Contains(buf.String(), "the radio's own") {
			t.Errorf("%s: %s", c.name, buf.String())
		}
	}
	setFlashKey(h8)
	if identFits([]byte("P31183\xff\xff")) == nil {
		t.Error("the TD-H8's firmware for a TD-H3")
	}
}

func TestNoUpdateOnH8(t *testing.T) {
	for ver, ok := range map[string]bool{"0.71.1 TD-H8": false, "0.71.1": true, "": builtIn(false) != nil} {
		if err := noUpdate("/dev/fake", func(string, time.Duration, func()) (string, bool) { return ver, false }); (err == nil) != ok {
			t.Errorf("%q: %v", ver, err)
		}
	}
}
