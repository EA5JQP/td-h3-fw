// The TD-H8. Its firmware is the TD-H3's, but its EEPROM has some things elsewhere (HARDWARE.md, EEPROM).
// Everything else in tdh3 works on the TD-H3's map: memory read from a TD-H8 is put in that order as it comes
// in, and an address is turned back into the TD-H8's as a block goes out. The file of a TD-H8's backup is in the
// radio's own order, and its ident ends in "H8".
package main

import (
	"bytes"
	"errors"
	"fmt"
	"slices"
	"strings"
	"time"
)

const eeSize = 0x2000

// h8At is where the TD-H8 keeps the byte the TD-H3 has at each address: every address once.
var h8At = func() (at [eeSize]int) {
	var used [eeSize]bool
	for a := range at {
		at[a] = -1
	}
	put := func(h3, h8 int) { at[h3], used[h8] = h8, true }
	run := func(h3, h8, n int) {
		for i := range n {
			put(h3+i, h8+i)
		}
	}
	for n := range maxChan { // names: 8 characters, 16 bytes apart
		run(nameBase+8*n, 0x0D40+16*n, 8)
	}
	run(usedBase, 0x1A00, 32)
	run(scanBase, 0x1A20, 32)
	run(0x1940, 0x1B70, 4)      // FM presets in use
	run(0x1950, 0x1B50, 32)     // stock's VFOs
	run(dtmfAddr, 0x1E30, 16*8) // DTMF codes
	for a := range at {         // the rest where it is, if nothing moved there
		if at[a] < 0 && !used[a] {
			put(a, a)
		}
	}
	free := 0
	for a := range at { // and what that leaves over, in order: nothing in tdh3 looks at it
		if at[a] < 0 {
			for used[free] {
				free++
			}
			put(a, free)
		}
	}
	return at
}()

// fromH8 puts a TD-H8's memory in the TD-H3's order, toH8 back.
func fromH8(mem []byte) []byte {
	out := make([]byte, eeSize)
	for a, p := range h8At {
		out[a] = mem[p]
	}
	return out
}

func toH8(mem []byte) []byte {
	out := make([]byte, eeSize)
	for a, p := range h8At {
		out[p] = mem[a]
	}
	return out
}

// isH8 says whether an ident, as handshake or a backup file has it, is a TD-H8's.
func isH8(ident []byte) bool { return len(ident) == 8 && string(ident[6:]) == "H8" }

// imageBytes is a backup file: the ident, then the EEPROM in the radio's own order.
func imageBytes(ident, mem []byte) []byte {
	if isH8(ident) {
		mem = toH8(mem)
	}
	return append(bytes.Clone(ident), mem...)
}

func model(h8 bool) string {
	if h8 {
		return "TD-H8"
	}
	return "TD-H3"
}

// sameModel refuses one radio's settings on the other: the frequencies, bands and menu aren't the same.
func sameModel(file, radio bool) error {
	if file == radio {
		return nil
	}
	return fmt.Errorf("the backup is a %s's and the radio is a %s: nothing was written; tdh3 channels copy puts its channels here",
		model(file), model(radio))
}

// ---- the clone protocol ----

var magicH8 = []byte("PVOJH\x1c\x14") // the TD-H8's hello; its answers are the TD-H3's

// radioPort is the port of a radio that may be either; handshake finds out which, once: the port stays the same radio's.
type radioPort struct {
	clonePort
	h8, known bool
}

func onH8(p port) bool { r, ok := p.(*radioPort); return ok && r.h8 }

// helloFor is the hello of the radio handshake found on p.
func helloFor(p port) []byte {
	if onH8(p) {
		return magicH8
	}
	return magic
}

// whichRadio says each radio's hello in turn until one is answered. The answer could be late, to the hello before,
// or left over from the last session (its 'E' is acked too), and the wrong map would scramble the radio's memory:
// so the hello that seems answered has to be answered again, with the line quiet.
func (r *radioPort) whichRadio(tries int) bool {
	hi := func(d time.Duration) bool {
		r.Write(helloFor(r))
		return bytes.Equal(readN(r, 1, d), []byte{6})
	}
	for try := range tries {
		if !r.known {
			r.h8 = try%2 == 1
		}
		if !hi(300 * time.Millisecond) {
			continue
		}
		if r.known {
			return true
		}
		readN(r, 64, 400*time.Millisecond)
		if hi(time.Second) {
			r.known = true
			return true
		}
	}
	return false
}

// h8Blocks are the TD-H8 blocks that hold the TD-H3's block addr.
func h8Blocks(addr int) (bs []int) {
	for _, p := range h8At[addr : addr+32] {
		if !slices.Contains(bs, p&^31) {
			bs = append(bs, p&^31)
		}
	}
	slices.Sort(bs)
	return
}

// readBlockH8 and sendBlockH8 are readBlock and sendBlock with addr on the TD-H3's map.
func readBlockH8(p port, addr int) ([]byte, error) {
	got := map[int][]byte{}
	for _, b := range h8Blocks(addr) {
		data, err := rawRead(p, b)
		if err != nil {
			return nil, err
		}
		got[b] = data
	}
	out := make([]byte, 32)
	for i, a := range h8At[addr : addr+32] {
		out[i] = got[a&^31][a&31]
	}
	return out, nil
}

func sendBlockH8(p port, addr int, data []byte) error {
	if len(data) != 32 || addr%32 != 0 {
		return fmt.Errorf("block %04X: %d bytes, want 32", addr, len(data))
	}
	for _, b := range h8Blocks(addr) {
		old, err := rawRead(p, b)
		if err != nil {
			return err
		}
		blk := bytes.Clone(old)
		for i, a := range h8At[addr : addr+32] {
			if a&^31 != b || blk[a&31] == data[i] {
				continue
			}
			for _, r := range neverWrite {
				if a >= r[0] && a < r[1] {
					return fmt.Errorf("byte %04X is in the calibration: refused", a)
				}
			}
			blk[a&31] = data[i]
		}
		if bytes.Equal(blk, old) {
			continue
		}
		if err := rawSend(p, b, blk); err != nil {
			return err
		}
	}
	return nil
}

// ---- the menu ----

// h8Hidden are the menu's items the TD-H8 leaves out (fw/main.c hidden_items); the others keep their numbers.
var h8Hidden = []int{2, 3, 4, 6, 13, 29, 31, 39, 45}

func hides(h8 bool, num int) bool { return h8 && slices.Contains(h8Hidden, num) }

func notOnH8(s setting) error {
	return errors.New("the TD-H8 has no " + s.name + " setting: nothing was changed")
}

// valueless are the menu's other items, which settingsTable doesn't have.
var valueless = map[int]string{19: "DTMF CODES", 26: "GROUP LINK", 27: "CH GROUPS", 28: "SCOPE", 29: "FREQ FIND", 30: "FM RADIO", 31: "WEATHER",
	32: "LAST HEARD", 33: "CH NAME", 34: "CH TO VFO", 35: "DELETE CH", 48: "PC LINK", 54: "VERSION"}

// itemNumber is the number of the item a menu row shows, 0 for none. The longest name that fits: VOX is not VOX DELAY.
func itemNumber(row string) (num int) {
	best := ""
	try := func(n int, name string) {
		if len(name) > len(best) && (row == name || strings.HasPrefix(row, name+" ")) {
			num, best = n, name
		}
	}
	for _, s := range settingsTable {
		try(s.num, s.name)
	}
	for n, name := range valueless {
		try(n, name)
	}
	return
}

// ---- the firmware ----

// h8Image says whether img is this firmware for the TD-H8: the name on its boot screen.
func h8Image(img []byte) bool { return bytes.Contains(img, []byte("TD-H8\x00")) }

// flashKey is the key that starts the loader when the radio is switched on: the flashlight's on the TD-H8, whose
// PTT is on the line the computer talks to.
var flashKey = "PTT"

func setFlashKey(img []byte) {
	if flashKey = "PTT"; h8Image(img) {
		flashKey = "the flashlight key"
	}
	switch flashFor = ""; {
	case h8Image(img):
		flashFor = "TD-H8"
	case imageVersion("", img) != "?":
		flashFor = "TD-H3"
	}
}

// flashFor is the radio the image being flashed is for: "TD-H8", "TD-H3", or "" when it doesn't say (TIDRADIO's).
var flashFor string

// identFits refuses the other radio's firmware when the memory could be read: its hello tells the two apart,
// TIDRADIO's firmware on them too, which boardFits can't.
func identFits(ident []byte) error {
	if m := model(isH8(ident)); flashFor != "" && flashFor != m {
		return errors.New("the radio is a " + m + " and this firmware is for the " + flashFor + ": nothing was changed")
	}
	return nil
}

// noUpdate says why this flasher can't take a release's place: they are all for the TD-H3. port "": every cable. ask is findRadio.
func noUpdate(port string, ask func(string, time.Duration, func()) (string, bool)) error {
	why := errors.New("the releases are for the TD-H3 only, so nothing was changed: flash a TD-H8 with tdh3 firmware flash IMAGE")
	if h8Image(builtIn(false)) {
		return why
	}
	ports := []string{port}
	if port == "" {
		ports = radioPorts()
	}
	h3 := builtIn(false) != nil // a release's own flasher
	for _, p := range ports {
		ver, _ := ask(p, askEach, nil)
		if strings.HasSuffix(ver, " TD-H8") {
			return why
		}
		h3 = h3 || ver != ""
	}
	if !h3 {
		return errors.New("can't tell which radio this is for, and the releases are for the TD-H3 only: plug in the TD-H3 with REMOTE on (MENU, REMOTE), or download its flasher from the release page")
	}
	return nil
}

func holdKey() string { return "switch the radio off, then hold " + flashKey + " and switch it on" }

// boardFits refuses the TD-H3's firmware for a radio that says it is a TD-H8, whose status line ends in it (ver,
// from findRadio). A TD-H8 with firmware from before it said so can't be told from a TD-H3.
func boardFits(ver string, img []byte) error {
	if strings.HasSuffix(ver, " TD-H8") && !h8Image(img) {
		return errors.New("the radio is a TD-H8 and this firmware isn't for it: nothing was changed")
	}
	return nil
}
