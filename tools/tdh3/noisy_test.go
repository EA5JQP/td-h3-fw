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
	delay    time.Duration         // how long an answer takes to arrive
	late     []lateReply           // the answers on their way
	a5       func() byte           // what it sends, as each A5, until it takes the hello
	loseByte func(n int) bool      // whether the n'th packet loses a byte on its way to the radio
	part     []byte                // a part packet the radio still holds
	partAt   time.Time
}

// partIdle is the longest the bootloader can hold a part packet: 700 passes of its loop
// (0x0103-0x0126), which takes in one byte a pass and so can't be slower than the bytes, 86.8 us each.
const partIdle = 61 * time.Millisecond

type lateReply struct {
	at time.Time
	b  []byte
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
	for len(l.late) > 0 && !time.Now().Before(l.late[0].at) {
		l.in.Write(l.late[0].b)
		l.late = l.late[1:]
	}
	if l.in.Len() == 0 {
		time.Sleep(time.Millisecond)
		if l.a5 != nil {
			p[0] = l.a5()
			return 1, nil
		}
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
	if l.loseByte != nil && l.loseByte(l.sent) {
		w = append(w[:9], w[10:]...)
	}
	if time.Since(l.partAt) > partIdle {
		l.part = nil
	}
	l.part, l.partAt = append(l.part, w...), time.Now()
	if len(l.part) < 36 {
		return len(b), nil
	}
	w, l.part = l.part[:36], append([]byte{}, l.part[36:]...)
	if l.started || sum8(w[4:]) != w[3] {
		return len(b), nil
	}
	switch blk := int(w[1])<<8 | int(w[2]); {
	case w[0] == 0xA0:
		l.flash, l.next, l.a5 = nil, 0, nil
	case (w[0] == 0xA1 || w[0] == 0xA2) && blk == l.next:
		l.flash = append(l.flash, w[4:]...)
		l.next++
		l.started = w[0] == 0xA2
		a := []byte{0xA3}
		if l.reply != nil {
			a = l.reply(blk)
		}
		if l.delay > 0 {
			l.late = append(l.late, lateReply{time.Now().Add(l.delay), a})
		} else {
			l.in.Write(a)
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

// timedFlash is noisyFlash with the real waits: how long n blocks take through l.
func timedFlash(t *testing.T, l *loader, n int) (took time.Duration, lost int) {
	t.Helper()
	img, start := testImage(n), time.Now()
	err := flash(l, img, func(e flashEvent) {
		if e == flashSpoiled {
			lost++
		}
	}, func(float64) {})
	if err != nil || !bytes.Equal(l.flash, img) {
		t.Fatalf("err %v, the radio holds %d of %d blocks", err, l.next, n)
	}
	return time.Since(start), lost
}

// Seven answers in ten spoiled ran at 0.86 s a block, 27 minutes a flash. A spoiled answer is still
// an answer, so the next block can go at once.
func TestSpoiledAnswersDontCrawl(t *testing.T) {
	r, l := rand.New(rand.NewPCG(1, 2)), newLoader()
	l.reply = func(blk int) []byte {
		if blk > 0 && blk < 199 && r.IntN(10) < 7 {
			return []byte{0xFF, 0xFD}
		}
		return []byte{0xA3}
	}
	if took, lost := timedFlash(t, l, 200); took > 10*time.Second || lost != 0 {
		t.Fatalf("200 blocks took %s, %d blocks counted as spoiled, want 0", took, lost)
	}
}

// Nearly half the blocks spoiled on the way in: silence, so it has to wait, but not 300 ms when
// this radio has been answering in a few.
func TestSpoiledBlocksDontCrawl(t *testing.T) {
	r, l := rand.New(rand.NewPCG(3, 4)), newLoader()
	spoiled := 0
	l.garbleTx = func(n int, w []byte) {
		if n > 12 && r.IntN(100) < 45 {
			w[4+r.IntN(32)] ^= 1
			spoiled++
		}
	}
	took, lost := timedFlash(t, l, 80)
	if took > 25*time.Second { // 49 s with a fixed 300 ms; ackLeast is as short as it can safely be
		t.Errorf("80 blocks took %s", took)
	}
	if lost < 10 || lost > spoiled {
		t.Errorf("counted %d blocks spoiled on the way, there were %d", lost, spoiled)
	}
}

// A second, stray A3 counted for a block that never got there: the radio still waits for that one,
// so it has to go again though the flasher thinks it's in.
func TestABlockWronglyCountedInGoesAgain(t *testing.T) {
	l, spoiled := newLoader(), false
	l.reply = func(blk int) []byte {
		if blk == 4 {
			return []byte{0xA3, 0xA3}
		}
		return []byte{0xA3}
	}
	l.garbleTx = func(n int, w []byte) {
		if w[0] == 0xA1 && w[2] == 5 && !spoiled {
			w[10] ^= 1
			spoiled = true
		}
	}
	if _, err := noisyFlash(t, l, 12); err != nil {
		t.Fatal(err)
	}
}

// The radio's own check is weak, so a flash that had many blocks spoiled on the way in says to do it
// again; spoiled answers alone put nothing wrong in the radio.
func TestDoubtfulFlashSaysFlashAgain(t *testing.T) {
	for _, in := range []bool{true, false} {
		var b bytes.Buffer
		old := out
		out = &b
		r, l := rand.New(rand.NewPCG(5, 6)), newLoader()
		if in {
			l.garbleTx = func(n int, w []byte) {
				if n > 12 && r.IntN(100) < 40 {
					w[4+r.IntN(32)] ^= 1
				}
			}
		} else {
			l.reply = func(blk int) []byte {
				if blk > 0 && r.IntN(100) < 40 {
					return []byte{0xFF, 0xFD}
				}
				return []byte{0xA3}
			}
		}
		_, err := flashSteps(l, testImage(60), true, false)
		out = old
		if err != nil || strings.Contains(b.String(), "plugged into the computer itself") != in {
			t.Errorf("spoiled on the way in %v: err %v, said %q", in, err, b.String())
		}
	}
}

// Twenty spoiled answers in a row, then one lost: all those blocks are in, so the one the radio waits
// for is well past the last clean answer.
func TestALongRunOfSpoiledAnswersGoesOn(t *testing.T) {
	l := newLoader()
	l.reply = func(blk int) []byte {
		switch {
		case blk >= 5 && blk < 25:
			return []byte{0xFF, 0xFD}
		case blk == 25:
			return nil
		}
		return []byte{0xA3}
	}
	if _, err := noisyFlash(t, l, 40); err != nil {
		t.Fatal(err)
	}
}

// Nothing but noise and a radio that takes no block: that's no flash, however much comes back.
func TestNoiseAloneIsNoFlash(t *testing.T) {
	l := newLoader()
	l.garbleTx = func(n int, w []byte) {
		if n > 6 {
			w[10] ^= 1
			l.in.Write([]byte{0xFF})
		}
	}
	if _, err := noisyFlash(t, l, 300); err == nil || !strings.Contains(err.Error(), "another cable") {
		t.Fatalf("err = %v", err)
	}
}

// A hub so slow that every answer comes after the flasher stopped waiting: it must learn to wait
// longer, not count each answer for the next block.
func TestSlowAnswersAreWaitedFor(t *testing.T) {
	l := newLoader()
	l.delay = 350 * time.Millisecond
	if took, _ := timedFlash(t, l, 20); took > 12*time.Second {
		t.Fatalf("20 blocks at 350 ms an answer took %s", took)
	}
	if l.sent > 20+1+8 { // hello, and a few to find out
		t.Errorf("sent %d packets for 20 blocks", l.sent)
	}
}

// A byte lost on the way leaves the radio with a part packet, and whatever comes before it drops that
// is taken for the rest of it. So a block goes again only once the radio must have dropped it.
func TestLostBytesDontSpoilTheNextTry(t *testing.T) {
	l := newLoader()
	r := rand.New(rand.NewPCG(7, 8))
	lost := 0
	l.loseByte = func(n int) bool {
		if n > 12 && r.IntN(10) == 0 {
			lost++
			return true
		}
		return false
	}
	timedFlash(t, l, 120)
	if extra := l.sent - 121; extra > 3*lost {
		t.Errorf("%d bytes lost cost %d extra packets", lost, extra)
	}
}

// The same with noise coming back, which looks like an answer.
func TestLostByteWithNoiseBack(t *testing.T) {
	l := newLoader()
	l.loseByte = func(n int) bool {
		if n%15 == 14 {
			l.in.WriteByte(0xFF)
			return true
		}
		return false
	}
	timedFlash(t, l, 80)
}

// The hello itself spoiled: the bootloader goes on with its A5s, and leaves for the old firmware after
// 300 of them. So hello goes again while they keep coming, and a spoiled A5 among them doesn't stop it.
func TestSpoiledHelloGoesAgain(t *testing.T) {
	l, n := newLoader(), 0
	l.a5 = func() byte {
		if n++; n%25 == 0 {
			return 0xFF
		}
		return 0xA5
	}
	l.garbleTx = func(n int, w []byte) {
		if n == 1 {
			w[20] ^= 4
		}
	}
	if _, err := noisyFlash(t, l, 6); err != nil {
		t.Fatal(err)
	}
}

// A window opened with a double-click closes when tdh3 ends, so a flash that ended in a warning has
// to hold it open; a clean one doesn't.
func TestAWarningAtTheEndHoldsTheWindow(t *testing.T) {
	old := out
	out = &bytes.Buffer{}
	defer func() { out = old; holdWindow = false }()
	for _, bad := range []bool{false, true} {
		holdWindow = false
		l := newLoader()
		if bad {
			l.garbleTx = func(n int, w []byte) {
				if n == 5 {
					w[10] ^= 1
				}
			}
		}
		if _, err := flashSteps(l, testImage(12), true, false); err != nil || holdWindow != bad {
			t.Errorf("spoiled %v: err %v, window held %v", bad, err, holdWindow)
		}
	}
}
