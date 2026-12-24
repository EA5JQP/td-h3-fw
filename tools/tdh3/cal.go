// tdh3 calibration reset: TIDRADIO's standard TX power calibration back onto a radio that lost its own, and
// checkCal, which says whether a memory still holds it.
//
// Nothing here writes the calibration: PC LINK refuses every write to it. CAL-STOCK asks the radio
// to put back the table it carries itself (fw/eeprom.c, ee_cal_stock), so no value goes down the
// cable and there is none to get wrong. The TD-H8 has no such table: calown.go.
package main

import (
	"bytes"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"time"

	"github.com/spf13/cobra"
)

// stockCal is what TIDRADIO's firmware writes at 0x1F50 on a radio whose memory is blank (its
// 0xC7AA, run in the emulator), and what both radios we have came with: LOW then HIGH, 14
// frequency segments each and 2 bytes that aren't powers, then a row whose use isn't known.
var stockCal = [48]byte{
	0x2D, 0x32, 0x32, 0x32, 0x2D, 0x28, 0x28, 0x28, 0x28, 0x28, 0x28, 0x28, 0x28, 0x39, 0x7E, 0x7F,
	0x78, 0x82, 0x82, 0x82, 0x82, 0x78, 0x82, 0x82, 0x82, 0x82, 0x82, 0x82, 0x82, 0x82, 0x00, 0x00,
	0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x00, 0x00,
}

var stockMark = [2]byte{0x85, 0x58} // at 0x1FF0

type calKind int

const (
	calStandard calKind = iota // TIDRADIO's standard table
	calOther                   // could be a radio's own, could be changed: nothing here can tell
	calBroken                  // missing, or not a TIDRADIO table
)

// checkCal looks at the calibration in an EEPROM image; why is the reason it isn't the standard one.
// It goes by the table itself, not by which firmware's marks are about: other firmware may leave none.
func checkCal(mem []byte) (k calKind, why string) {
	t := mem[0x1F50:0x1F70] // LOW and HIGH; the row after them varies between good radios
	if !calibrated(mem) {
		return calBroken, "TIDRADIO's marker for it is gone"
	}
	if bytes.Equal(t, stockCal[:32]) {
		return calStandard, ""
	}
	rising := true
	for i := range t[1:] {
		rising = rising && t[i] <= t[i+1]
	}
	if rising || mem[0x1E00] == 0x57 && mem[0x1F00] == 0xD1 { // the marks: nicFW's public eeprom.md
		return calBroken, "another firmware's data runs through it"
	}
	for seg := range 14 {
		if lo, hi := t[seg], t[16+seg]; lo < 10 || hi > 199 || lo >= hi { // 10-199: what fw/radio.c transmits with
			return calBroken, "its values can't be transmit powers"
		}
	}
	return calOther, "it isn't TIDRADIO's standard table"
}

// calBytes is the part of mem CAL-STOCK writes.
func calBytes(mem []byte) []byte {
	return append(bytes.Clone(mem[0x1F50:0x1F80]), mem[0x1FF0:0x1FF2]...)
}

// loadStockCal asks for CAL-STOCK in its own clone session and reads the memory back. took: the radio
// said yes; firmware that doesn't know the message never does.
func loadStockCal(p port) (got []byte, took bool, err error) { return loadCal(p, []byte("CAL-STOCK")) }

func loadCal(p port, msg []byte) (got []byte, took bool, err error) {
	if _, err := handshake(p); err != nil {
		return nil, false, err
	}
	defer p.Write([]byte("E")) // td-h3-fw restarts with it
	p.Write(msg)
	took = bytes.Equal(readN(p, 1, time.Second), []byte{6})
	mem := make([]byte, 0x2000)
	for _, a := range []int{0x1F40, 0x1F60, 0x1FE0} {
		b, err := readBlock(p, a)
		if err != nil {
			return nil, took, err
		}
		copy(mem[a:], b)
	}
	return calBytes(mem), took, nil
}

func runCalReset(portName string, replace, ask bool) error {
	var err error
	if portName == "" {
		if portName, err = findPort(); err != nil {
			return err
		}
	}
	if ask && !isTerm(os.Stdin) {
		return errors.New("not a terminal to press Enter in: pass --yes")
	}
	say("")
	row("radio", valS.Render(portName))
	row("loads", "TIDRADIO's standard transmit power calibration")
	row("for", "a radio that lost its own to other firmware, with no backup of it")
	row("keeps", "the channels, the settings and everything else")
	row("backup", "the whole radio first, into "+valS.Render(backupDir+string(filepath.Separator)))
	if ask {
		end := watchStop()
		err := enter(ambS.Render("Enter") + " loads it" + noteS.Render(" (radio in PC LINK: MENU, 4 8, MENU), Ctrl-C stops"))
		end()
		if err != nil {
			return err
		}
	}
	p, err := openClone(portName)
	if err != nil {
		return err
	}
	defer p.Close()
	path, mem, err := radioBackup(p)
	if err != nil {
		return err
	}
	okLine("backup saved: " + path)
	if onH8(p) { // its firmware refuses CAL-STOCK too
		return errors.New("the radio is a TD-H8 and this table is the TD-H3's, with more power than a TD-H8's own: nothing was written; tdh3 calibration restore puts back a TD-H8's own from a backup")
	}
	switch k, why := checkCal(mem); {
	case k == calStandard:
		okLine("the radio already has the standard calibration: nothing was written")
		return nil
	case k == calOther && !replace:
		return errors.New("the radio has a calibration, but it isn't TIDRADIO's standard one: it may be this radio's own, so nothing was written (--replace loads the standard one over it)")
	default:
		warnLine("the calibration on the radio: " + why)
	}
	got, took, err := loadStockCal(p)
	want := append(bytes.Clone(stockCal[:]), stockMark[:]...)
	switch {
	case err != nil && !took:
		return errors.New("the radio didn't take it. TIDRADIO's firmware and older versions of this one can't: put on the newest with tdh3 flash, then run this again")
	case err != nil:
		return fmt.Errorf("stopped part-way, run it again; the radio's old memory is in %s: %w", path, pcLinkErr(err))
	case bytes.Equal(got, calBytes(mem)):
		return errors.New("nothing was written: the firmware on the radio can't do this. Put on the newest with tdh3 flash, then run this again")
	case !bytes.Equal(got, want):
		return fmt.Errorf("the calibration didn't read back right: don't transmit, run this again; the radio's old memory is in %s", path)
	}
	okLine("the standard calibration is on the radio, which restarts with it")
	warnLine("check its power on a power meter, into a dummy load, before you rely on it:")
	say("     it is a general table, not one measured on your radio")
	return nil
}

func calCmd(port *string) *cobra.Command {
	cal := &cobra.Command{Use: "calibration", Short: "The radio's transmit power calibration"}
	var yes, replace bool
	stock := &cobra.Command{
		Use:   "reset",
		Short: "Load TIDRADIO's standard TX power calibration (for a radio that lost its own)",
		Long: "For a radio that says TX BLOCKED because other firmware overwrote its transmit power\n" +
			"calibration, when there is no backup of it. Over PC LINK (MENU, 4 8, MENU): the radio puts\n" +
			"back the table TIDRADIO's own firmware writes on a blank radio, and restarts with it.\n" +
			"Shows what it will do and waits for Enter. The channels and settings stay. It saves the\n" +
			"whole radio to backups/td-h3-DATE-TIME.bin in the current folder first. A calibration that\n" +
			"may be the radio's own is left alone unless --replace.\n\n" +
			"It is a general table, not one measured on your radio: check the power on a power meter,\n" +
			"into a dummy load, before you rely on it.",
		Args: cobra.NoArgs,
		RunE: func(*cobra.Command, []string) error { return runCalReset(*port, replace, !yes) },
	}
	stock.Flags().BoolVarP(&yes, "yes", "y", false, "don't wait for Enter")
	stock.Flags().BoolVar(&replace, "replace", false, "also over a calibration that may be the radio's own")
	cal.AddCommand(stock, calRestoreCmd(port))
	return cal
}
