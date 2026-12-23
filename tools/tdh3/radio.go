package main

import (
	"bytes"
	"errors"
	"fmt"
	"io"
	"slices"
	"time"
)

// port is what both protocols need from a serial port (go.bug.st/serial satisfies it).
type port interface {
	io.ReadWriter
	SetReadTimeout(time.Duration) error
}

// readN reads n bytes or gives up after d.
func readN(p port, n int, d time.Duration) []byte {
	b, _ := readErr(p, n, d)
	return b
}

// readErr is readN that also says why it stopped early: a port that went away isn't a quiet one.
func readErr(p port, n int, d time.Duration) (buf []byte, err error) {
	p.SetReadTimeout(max(time.Millisecond, min(d, 50*time.Millisecond)))
	tmp, end := make([]byte, 64), time.Now().Add(d)
	for len(buf) < n && time.Now().Before(end) {
		k, err := p.Read(tmp[:min(64, n-len(buf))])
		if err != nil {
			return buf, err
		}
		buf = append(buf, tmp[:k]...)
	}
	return buf, nil
}

func sum8(b []byte) (s byte) {
	for _, x := range b {
		s += x
	}
	return
}

// ---- clone protocol (38400). Facts from nicsure's protocol.txt notes and CHIRP chirp/drivers/tdh8.py ----

var magic = []byte("PVOJH\x5c\x14")

var errNoHello = errors.New("no answer to the TD-H3's hello or the TD-H8's: radio off, wrong port, or other firmware")

// handshake starts a clone session: hello (retried), ident, accept. It returns the radio's ident.
func handshake(p port) (ident []byte, err error) { return handshakeTries(p, 20) }

func handshakeTries(p port, tries int) (ident []byte, err error) {
	r, ok := p.(*radioPort)
	if ok {
		ok = r.whichRadio(max(tries, 6)) // 3 for each
	}
	for n := 0; r == nil && n < tries; n++ { // td-h3-fw drops the first hello while it switches to PC LINK
		p.Write(magic)
		if bytes.Equal(readN(p, 1, 300*time.Millisecond), []byte{6}) {
			ok = true
			break
		}
	}
	if !ok {
		return nil, errNoHello
	}
	readN(p, 64, 400*time.Millisecond) // a late ack to a retried hello would shift every reply after it
	p.Write([]byte{2})
	ident = readN(p, 8, time.Second)
	p.Write([]byte{6})
	if a := readN(p, 1, time.Second); !bytes.Equal(a, []byte{6}) {
		return nil, fmt.Errorf("radio refused clone (% x)", a)
	}
	if onH8(p) && len(ident) == 8 {
		copy(ident[6:], "H8") // the radio's own answer is the TD-H3's
	}
	return ident, nil
}

// readBlock reads the 32 bytes at addr (32-byte aligned), on the TD-H3's map whichever radio it is.
func readBlock(p port, addr int) ([]byte, error) {
	if onH8(p) {
		return readBlockH8(p, addr)
	}
	return rawRead(p, addr)
}

// rawRead is readBlock on the radio's own map.
func rawRead(p port, addr int) ([]byte, error) {
	cmd := []byte{'R', byte(addr >> 8), byte(addr), 0x20}
	p.Write(cmd)
	r := readN(p, 37, 2*time.Second)
	if len(r) != 37 || r[0] != 'W' || !bytes.Equal(r[1:4], cmd[1:]) {
		return nil, fmt.Errorf("block %04X: bad reply % x", addr, r)
	}
	data := r[4:36] // W a a n [32] sum, as clone.c, stock and CHIRP send it (HARDWARE.md)
	if sum8(data) != r[36] {
		return nil, fmt.Errorf("block %04X: checksum", addr)
	}
	return data, nil
}

// backup reads all 8 KB of EEPROM. It only ever sends hello, ident, R and E.
func backup(p port, onBlock func(int)) (ident, mem []byte, err error) {
	return backupTries(p, 20, onBlock)
}

func backupTries(p port, tries int, onBlock func(int)) (ident, mem []byte, err error) {
	if ident, err = handshakeTries(p, tries); err != nil {
		return nil, nil, err
	}
	defer p.Write([]byte("E"))
	mem, err = readAll(p, onBlock)
	return ident, mem, err
}

// readAll reads all 8 KB inside a clone session that has already started.
func readAll(p port, onBlock func(int)) (mem []byte, err error) {
	for addr := 0; addr < 0x2000; addr += 0x20 {
		data, err := rawRead(p, addr)
		if err != nil {
			return nil, err
		}
		mem = append(mem, data...)
		onBlock(addr / 0x20)
	}
	if onH8(p) {
		mem = fromH8(mem)
	}
	return mem, nil
}

// calibrated reports whether the factory TX-power block is there (stock's magic 0x85 at 0x1FF0).
func calibrated(mem []byte) bool { return len(mem) > 0x1FF0 && mem[0x1FF0] == 0x85 }

// ---- bootloader (115200). Facts from our disassembly of h3bootloader.bin and nicsure's
// firmware_flash_protocol.txt notes; the same bytes nicsure's TDH3Flash sends, none of its code ----

const appMax = 0xF800 // bootloader owns 0xF800-0xFFFF and erases only below it

func check(img []byte) error {
	if len(img) == 0 || len(img) > appMax {
		return fmt.Errorf("%d bytes: must be 1..%d (0xF800); larger would program over the bootloader", len(img), appMax)
	}
	if len(img) < 3 || img[0] != 0x02 {
		return fmt.Errorf("no LJMP reset vector at 0x0000 (first byte 0x%02X)", img[0])
	}
	if t := int(img[1])<<8 | int(img[2]); t >= len(img) {
		return fmt.Errorf("reset vector jumps to 0x%04X, outside the %d-byte image", t, len(img))
	}
	return nil
}

// packets: 36 bytes each, id (A1, last A2), block BE16, sum8, 32 data zero-padded.
func packets(img []byte) [][]byte {
	n := (len(img) + 31) / 32
	out := make([][]byte, n)
	for blk := range n {
		data := make([]byte, 32) // the last block is zero-padded
		copy(data, img[blk*32:])
		id := byte(0xA1)
		if blk == n-1 {
			id = 0xA2
		}
		out[blk] = append([]byte{id, byte(blk >> 8), byte(blk), sum8(data)}, data...)
	}
	return out
}

var hello = append([]byte{0xA0, 0xEE, 0x74, 0x71, 0x07, 0x74}, bytes.Repeat([]byte{0x55}, 30)...)

const bootA5s = 8 // the bootloader sends nothing but A5 while it waits: a run this long never comes from REMOTE

// What flash tells its caller while it waits on the radio.
type flashEvent int

const (
	flashFound    flashEvent = iota // the bootloader answered: erasing
	flashNoAnswer                   // block 0 went unanswered: power-cycle with PTT held, flash starts over
	flashResent                     // a block or its answer was spoiled on the way and it took another try
	flashSpoiled                    // a block was spoiled on its way to the radio (not just its answer)
)

// bootHandshake waits for bootA5s A5 bytes in a row (our firmware's REMOTE stream holds A5 bytes too,
// its sync is A5 5A, and twice a lone A5 in it passed for the bootloader, so blocks went to the
// running radio), answers hello, and returns once the A5s have stopped for 500 ms: the bootloader
// then waits for block 0. Before that, 500 ms with nothing starts the count again.
func bootHandshake(p port, on func(flashEvent)) error {
	const quiet = 500 * time.Millisecond
	run, stray, answered, last, asked := 0, 0, false, time.Now(), time.Time{}
	readable := time.Now()
	for {
		b, err := readErr(p, 1, 100*time.Millisecond)
		if err == nil || err == io.EOF {
			readable = time.Now()
		} else if time.Since(readable) > quiet { // the port is gone: it would wait here for ever
			return fmt.Errorf("lost the radio's cable (%w): plug it in again, on the computer itself if it was on a hub, and flash again", err)
		} else {
			time.Sleep(10 * time.Millisecond)
		}
		if len(b) == 0 {
			switch {
			case time.Since(last) < quiet:
			case answered:
				return nil
			default:
				run = 0
			}
			continue
		}
		last = time.Now()
		switch {
		case b[0] != 0xA5 && answered: // a spoiled A5, if there are only a few
			if stray++; stray > 64 {
				return fmt.Errorf("unexpected 0x%02X during handshake", b[0])
			}
		case b[0] != 0xA5:
			run = 0
		case answered:
			if time.Since(asked) < ackWait {
				continue
			}
			// Still A5s: hello was spoiled. After 300 A5s it would leave for the old firmware.
			if _, err := p.Write(hello); err != nil {
				return err
			}
			asked = time.Now()
		default:
			if run++; run == bootA5s {
				answered, asked = true, time.Now()
				on(flashFound)
				if _, err := p.Write(hello); err != nil {
					return err
				}
			}
		}
	}
}

func flash(p port, img []byte, on func(flashEvent), progressFn func(float64)) error {
	pk := packets(img)
again:
	if err := bootHandshake(p, on); err != nil {
		return err
	}
	pace := &pace{wait: ackWait}
	for i := 0; i < len(pk); {
		next, heard, err := flashBlock(p, pk, i, pace, on)
		switch {
		case err != nil:
			return err
		case next >= 0:
			i = next
			progressFn(float64(i) / float64(len(pk)))
		case i == 0: // still nothing: start over from a fresh power-on
			on(flashNoAnswer)
			for len(readN(p, 64, time.Second)) > 0 {
			}
			goto again
		case i == len(pk)-1:
			return errors.New("the last block went unanswered: if the radio doesn't start, power-cycle it with " + flashKey + " held and flash again")
		default:
			return fmt.Errorf("block %d: no good answer in %d tries (% x): use another cable, or a USB port on the computer itself instead of a hub; then power-cycle with %s held and flash again", i, blockTries, heard[:min(len(heard), 8)], flashKey)
		}
	}
	return nil
}

// flashBlock gets block i in and returns the block the radio wants next, -1 if none went in, and
// what came back instead of an A3. on hears flashResent if it took more than one try, and
// flashSpoiled if that was the block itself.
//
// No A3 means the block was spoiled on the way there, or its A3 on the way back. The bootloader
// can't say which: a block it already has, one with a bad sum and one further on than it expects
// all go without an answer and change nothing (h3bootloader.bin 0x0175-0x017D, 0x01DE-0x01E8,
// 0x0265-0x0279). So the next block goes too: its A3 means both are in, as it is written only once
// this one is. If that stays quiet, this one goes again, and then one block further on each try,
// as the next one's A3 may have been spoiled as well. The bootloader sends nothing but the A3, so
// anything else that comes back was most likely one: then the next block goes at once, and later tries
// start after it. Noise can pass for an answer too, and a late or stray A3 can count for a block that
// never got there, so every third try goes over all of them, from lookBack blocks before i.
func flashBlock(p port, pk [][]byte, i int, pc *pace, on func(flashEvent)) (next int, heard []byte, err error) {
	last, tries, lastSent, lastHeard, silent := len(pk)-1, blockTries, 0, false, false
	in := i - 1 // the last block that seems to be in
	if i == 0 {
		tries = block0Tries
	}
	for try := 1; try <= tries && lastSent < lastTries; try++ {
		from, to := in+1, in+1+min(try, lookAhead)
		if i == 0 {
			from = 0
		} else if try%3 == 0 {
			from = max(1, i-lookBack)
			readN(p, 64, ackLeast) // if what came back was noise, the radio may hold a part packet
		}
		for k := from; k <= min(to, last); k++ {
			wait, settle := pc.wait, ackSettle
			if k == 0 {
				wait, settle = time.Second, time.Second
			} else if i == 0 && len(heard) == 0 && try != tries/2 {
				break // block 0 is most likely lost in the erase (block0Tries): ask the next ones just once
			}
			sent := time.Now()
			if _, err := p.Write(pk[k]); err != nil {
				return -1, heard, fmt.Errorf("block %d: %w", k, err)
			}
			junk, ok := ack(p, wait, settle)
			if ok {
				if k > 0 && len(junk) == 0 && !silent {
					pc.took(time.Since(sent))
				}
				if k != i || i > 0 && try > 1 {
					on(flashResent)
					if k <= i {
						on(flashSpoiled)
					}
					for silent { // a late A3 must not count for a later block
						b := readN(p, 64, pc.wait*3/2)
						if len(b) == 0 {
							break
						}
						if bytes.IndexByte(b, 0xA3) >= 0 { // it does answer, only later than we wait
							*pc = pace{wait: 4 * ackWait}
						}
					}
				}
				return k + 1, heard, nil
			}
			heard = append(heard, junk...)
			if len(junk) == 0 {
				silent = true
			} else if k > in {
				if in = k; in-i >= maxAhead {
					return -1, heard, nil
				}
				to = max(to, k+1)
			}
			if k == last {
				lastSent++
				// A5s are a bootloader just switched on, not a spoiled A3
				lastHeard = lastHeard || slices.ContainsFunc(junk, func(b byte) bool { return b != 0xA5 })
			}
		}
	}
	if lastHeard {
		// The last block started the new firmware, which won't answer for it. The bootloader sends
		// nothing but the A3, so what came back was that, spoiled. The caller asks the radio its
		// version next.
		on(flashResent)
		return last + 1, heard, nil
	}
	return -1, heard, nil
}

// pace is how long to wait for an A3: four times what this radio and cable have been taking, so a
// lost block costs little, and up to 4 ackWait if its
// answers turn out to come late.
type pace struct {
	wait, slow time.Duration
	seen       int
}

func (pc *pace) took(d time.Duration) {
	pc.slow = max(d, pc.slow*15/16) // the slowest lately
	if pc.seen++; pc.seen >= 4 {
		pc.wait = min(4*ackWait, max(ackLeast, 4*pc.slow))
	}
}

// ackWait is how long an A3 may take until pace knows better (it comes in a few ms; a hub adds some).
var ackWait = 300 * time.Millisecond

const (
	// ackLeast outlasts a part packet: the bootloader drops one after 700 passes of its loop
	// (0x0103-0x0126), at most 61 ms, as it keeps up with a byte each 87 us at one byte a pass.
	// A block sent sooner would be taken for the rest of it.
	ackLeast   = 70 * time.Millisecond
	ackSettle  = 20 * time.Millisecond // quiet for this long after a spoiled A3: no more of it is coming
	blockTries = 25                    // how often a block goes. At 45% spoiled, ten in a row happen once in 3,000 blocks
	lastTries  = 8                     // the last one goes less often: after it the new firmware starts, and shouldn't hear blocks once it runs
	lookAhead  = 3
	lookBack   = 3
	maxAhead   = 64 // this many answers in a row spoiled is noise, not answers
)

// block0Tries is how often block 0 goes, a second apart, before the flasher asks for a power-cycle.
// The bootloader erases right after the handshake without reading the UART (h3bootloader.bin
// 0x01A5-0x01CD: 124 sector erases, no SCON1 poll) and says nothing when it's done, so a block 0
// that comes before the erase ends is lost but for a byte, which it drops after a short idle
// (0x0103-0x0126). Sent 500 ms after the A5s stop, block 0 came too early on most first tries (a
// programmed flash likely erases slower than the blank one a power-cycle retry finds, which got
// through). The bootloader waits for it with no timeout, so sending it again is enough.
const block0Tries = 10

// ack waits up to d for the bootloader's 0xA3, skipping stray bytes before it (a block 0 once
// came back as a lone 0xE0 before the ack). After such a byte it waits only settle for the next.
func ack(p port, d, settle time.Duration) ([]byte, bool) {
	var junk []byte
	deadline := time.Now().Add(d)
	for time.Now().Before(deadline) {
		wait := time.Until(deadline)
		if len(junk) > 0 {
			wait = min(wait, settle)
		}
		b := readN(p, 1, wait)
		if len(b) == 0 {
			break
		}
		if b[0] == 0xA3 {
			return junk, true
		}
		junk = append(junk, b[0])
	}
	return junk, false
}

// progressBar draws the bar plus blocks, kilobytes, elapsed time and time left.
func progressBar(size int) func(float64) {
	last, facts := -1, progressFacts(size)
	return func(f float64) {
		s := facts(f)                         // first, so the clock starts on the first block
		if pct := int(f * 100); pct == last { // redraw once per percent, not per block
			return
		} else {
			last = pct
		}
		fmt.Fprintf(out, "\r\x1b[2K  %s  %s", bar(f, 30), s)
		if f >= 1 {
			fmt.Fprintln(out)
		}
	}
}

// clock is the numbers line's time (the manual's GIF runs its own).
var clock = time.Now

// progressFacts returns the numbers line after the percent: blocks, kilobytes, elapsed time and
// time left, timed from its first call (the first block, not the wait for flash mode).
func progressFacts(size int) func(float64) string {
	blocks := (size + 31) / 32
	var start time.Time
	return func(f float64) string {
		if start.IsZero() {
			start = clock()
		}
		el := clock().Sub(start)
		left := ""
		if f > 0.02 && f < 1 {
			left = fmt.Sprintf("  %s left", (time.Duration(float64(el)/f) - el).Round(time.Second))
		}
		return noteS.Render(fmt.Sprintf("%*d/%d blocks  %4.1f/%.1f KB  %s%s",
			len(fmt.Sprint(blocks)), int(f*float64(blocks)+0.5), blocks, f*float64(size)/1024, float64(size)/1024, el.Round(time.Second), left))
	}
}
