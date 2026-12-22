package main

import (
	"bytes"
	"errors"
	"math/rand/v2"
	"strings"
	"testing"
	"time"
)

// loader is h3bootloader.bin's packet handler (0x0128-0x0279) on a cable that spoils bytes: the
// block it expects is written, read back and answered A3; a block it has, one further on, and one
// with a bad sum or a byte missing get no answer and change nothing; A0 erases and starts again.
type loader struct {
	in       bytes.Buffer
	flash    []byte
	next     int
	started  bool                  // the last block (A2) went in: the app runs, nothing answers
	sent     int                   // packets the flasher sent
	garbleTx func(n int, w []byte) // spoils the n'th packet on its way to the radio
	reply    func(blk int) []byte  // what arrives of blk's A3 (nil: the A3 itself)
	dead     bool                  // the port is gone
}

func newLoader() *loader {
	l := &loader{}
	l.in.Write(bytes.Repeat([]byte{0xA5}, 10))
	return l
}

func (l *loader) SetReadTimeout(time.Duration) error { return nil }

func (l *loader) Read(p []byte) (int, error) {
	if l.dead {
		return 0, errors.New("port has been closed")
	}
	if l.in.Len() == 0 {
		time.Sleep(time.Millisecond)
		return 0, nil
	}
	return l.in.Read(p)
}

func (l *loader) Write(b []byte) (int, error) {
	if l.dead {
		return 0, errors.New("port has been closed")
	}
	w := append([]byte{}, b...)
	if l.sent++; l.garbleTx != nil {
		l.garbleTx(l.sent, w)
	}
	if l.started || len(w) != 36 || sum8(w[4:]) != w[3] {
		return len(b), nil
	}
	switch blk := int(w[1])<<8 | int(w[2]); {
	case w[0] == 0xA0:
		l.flash, l.next = nil, 0
	case (w[0] == 0xA1 || w[0] == 0xA2) && blk == l.next:
		l.flash = append(l.flash, w[4:]...)
		l.next++
		l.started = w[0] == 0xA2
		if l.reply == nil {
			l.in.WriteByte(0xA3)
		} else {
			l.in.Write(l.reply(blk))
		}
	}
	return len(b), nil
}

func testImage(blocks int) []byte {
	img := make([]byte, blocks*32)
	for i := range img {
		img[i] = byte(i*7 + i/32)
	}
	copy(img, []byte{0x02, 0x00, 0x03})
	return img
}

// noisyFlash flashes n blocks through l and checks that the radio holds every byte.
func noisyFlash(t *testing.T, l *loader, n int) (resent int, err error) {
	t.Helper()
	old := ackWait
	ackWait = 15 * time.Millisecond
	defer func() { ackWait = old }()
	img, done := testImage(n), make(chan error, 1)
	go func() {
		done <- flash(l, img, func(e flashEvent) {
			if e == flashResent {
				resent++
			}
		}, func(float64) {})
	}()
	select {
	case err = <-done:
	case <-time.After(20 * time.Second):
		t.Fatal("flash hung")
	}
	if err == nil && (!l.started || !bytes.Equal(l.flash, img)) {
		t.Fatalf("flash says it worked, but the radio holds %d of %d bytes, right: %v, started: %v",
			len(l.flash), len(img), bytes.Equal(l.flash, img), l.started)
	}
	return resent, err
}

// Through a powered hub block 5's A3 came back as FF FD. The block was in, and the bootloader never
// answers a block it already has, so the flasher must go by the next one's answer.
func TestGarbledAckGoesOn(t *testing.T) {
	for _, reply := range [][]byte{{0xFF, 0xFD}, {}} { // spoiled, and lost altogether
		l := newLoader()
		l.reply = func(blk int) []byte {
			if blk == 5 {
				return reply
			}
			return []byte{0xA3}
		}
		if n, err := noisyFlash(t, l, 12); err != nil || n != 1 {
			t.Fatalf("reply % x: err %v, %d blocks resent, want 1", reply, err, n)
		}
	}
}

func TestGarbledFirstAckGoesOn(t *testing.T) {
	for _, reply := range [][]byte{{0xFF, 0xFD}, {}} {
		l := newLoader()
		l.reply = func(blk int) []byte {
			if blk == 0 {
				return reply
			}
			return []byte{0xA3}
		}
		if _, err := noisyFlash(t, l, 4); err != nil {
			t.Fatal(err)
		}
	}
}

// The block itself spoiled on the way: the bootloader drops it, and it goes again.
func TestSpoiledBlockGoesAgain(t *testing.T) {
	l := newLoader()
	l.garbleTx = func(n int, w []byte) {
		if n == 4 { // hello is 1: this is block 2
			w[10] ^= 0x08
		}
	}
	if n, err := noisyFlash(t, l, 6); err != nil || n != 1 {
		t.Fatalf("err %v, %d blocks resent, want 1", err, n)
	}
}

// The last block starts the new firmware, so nothing can answer for it any more. Something came
// back, so it's in: the caller asks the radio its version next. With nothing at all it isn't known.
func TestGarbledLastAck(t *testing.T) {
	for _, reply := range [][]byte{{0xFF, 0xFD}, {}} {
		l := newLoader()
		l.reply = func(blk int) []byte {
			if blk == 5 {
				return reply
			}
			return []byte{0xA3}
		}
		_, err := noisyFlash(t, l, 6)
		if len(reply) > 0 && err != nil {
			t.Fatal(err)
		}
		if len(reply) == 0 && err == nil {
			t.Fatal("no answer at all to the last block passed as a finished flash")
		}
	}
}

// One byte in 30 of the answers and one packet in 15 spoiled, at random: the radio ends up
// with every byte right (noisyFlash checks), whatever order the losses come in.
func TestNoisyCableNeverMisplacesABlock(t *testing.T) {
	for seed := range uint64(12) {
		r, l := rand.New(rand.NewPCG(seed, 1)), newLoader()
		l.reply = func(blk int) []byte {
			if blk == 0 {
				return []byte{0xA3}
			}
			switch r.IntN(30) {
			case 0:
				return []byte{0xFF, 0xFD}
			case 1:
				return nil
			case 2:
				return []byte{0xE0, 0xA3}
			}
			return []byte{0xA3}
		}
		l.garbleTx = func(n int, w []byte) {
			if n > 2 && r.IntN(15) == 0 { // hello and block 0 have tests of their own
				w[4+r.IntN(32)] ^= 1 << r.IntN(8)
			}
		}
		if _, err := noisyFlash(t, l, 80); err != nil && l.next < 80 {
			t.Fatalf("seed %d: %v (radio holds %d blocks)", seed, err, l.next)
		}
	}
}

// Every answer late, after the flasher has already sent the block again: late ones must not count
// for a later block.
func TestLateAcksDontCountForLaterBlocks(t *testing.T) {
	l := newLoader()
	l.reply = func(blk int) []byte {
		if blk%4 == 2 {
			return nil
		}
		if blk%4 == 3 {
			return []byte{0xA3, 0xA3} // the late one, then its own
		}
		return []byte{0xA3}
	}
	if _, err := noisyFlash(t, l, 40); err != nil {
		t.Fatal(err)
	}
}

func TestACableThatNeverWorksStops(t *testing.T) {
	l := newLoader()
	l.garbleTx = func(n int, w []byte) {
		if n > 6 {
			w[10] ^= 1
		}
	}
	_, err := noisyFlash(t, l, 12)
	if err == nil || !strings.Contains(err.Error(), "block 5") || !strings.Contains(err.Error(), "another cable") {
		t.Fatalf("err = %v", err)
	}
}

// A port that went away (a hub that dropped the radio as it switched off) read as silence, and
// the flasher waited for PTT for ever.
func TestLostPortStops(t *testing.T) {
	l := newLoader()
	l.dead = true
	if _, err := noisyFlash(t, l, 2); err == nil || !strings.Contains(err.Error(), "lost the radio's cable") {
		t.Fatalf("err = %v", err)
	}
}

// Switched off and on again as the last block went: the bootloader's A5s are not its answer.
func TestPowerCycleOnTheLastBlockIsNoAnswer(t *testing.T) {
	l := newLoader()
	l.reply = func(blk int) []byte {
		if blk == 5 {
			l.next, l.flash, l.started = 0, nil, false
			return bytes.Repeat([]byte{0xA5}, 20)
		}
		return []byte{0xA3}
	}
	if _, err := noisyFlash(t, l, 6); err == nil {
		t.Fatal("the bootloader's A5s passed as a finished flash")
	}
}
