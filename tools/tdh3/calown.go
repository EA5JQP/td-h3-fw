// tdh3 calibration restore: a TD-H8's own TX power calibration back from a backup of that radio. There is no
// standard table to load instead (cal.go): the TD-H3's has more power than a TD-H8's own.
//
// CAL-OWN sends the whole table with a checksum, and the radio writes it only if every value in it would do
// (fw/eeprom.c, ee_cal_own). An ordinary write to those bytes is still refused, here and there.
package main

import (
	"bytes"
	"errors"
	"fmt"
	"os"
	"path/filepath"

	"github.com/spf13/cobra"
)

// calSegs are the frequencies of the table's 14 segments, in MHz (fw/radio.c, tx_duty).
var calSegs = [14]string{"136-139", "140-149", "150-159", "160-169", "170-175",
	"350-409", "410-419", "420-429", "430-439", "440-449", "450-459", "460-469", "470-599", "200-349"}

func calOwnMsg(cal []byte) []byte {
	var sum byte
	for _, b := range cal {
		sum += b
	}
	return append(append([]byte("CAL-OWN"), cal...), sum)
}

// calDiff lists the powers that differ between two memories.
func calDiff(from, to []byte) (out [][2]string) {
	for i, name := range []string{"LOW", "HIGH"} {
		for seg, mhz := range calSegs {
			if a := 0x1F50 + 16*i + seg; from[a] != to[a] {
				out = append(out, [2]string{name, fmt.Sprintf("%s MHz: %d -> %d", mhz, from[a], to[a])})
			}
		}
	}
	return
}

func runCalRestore(portName, file string, replace, ask bool) error {
	src, h8, err := loadImageOf(file)
	if err != nil {
		return err
	}
	if !h8 {
		return fmt.Errorf("%s is a TD-H3's backup, and this is for the TD-H8 only: nothing was written; a TD-H3 that lost its calibration: tdh3 calibration reset", file)
	}
	switch k, why := checkCal(src); k {
	case calBroken:
		return fmt.Errorf("%s holds no calibration, %s: nothing was written; try an older backup", file, why)
	case calStandard:
		return fmt.Errorf("the calibration in %s is the TD-H3's, with more power than a TD-H8's own: nothing was written", file)
	}
	if portName == "" {
		if portName, err = findPort(); err != nil {
			return err
		}
	}
	if ask && !isTerm(os.Stdin) {
		return errors.New("not a terminal to press Enter in: pass --yes")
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
	if !onH8(p) {
		return errors.New("the radio is a TD-H3 and the backup a TD-H8's: nothing was written")
	}
	want := calBytes(src)
	if bytes.Equal(calBytes(mem), want) {
		okLine("the radio already has this calibration: nothing was written")
		return nil
	}
	kind, why := checkCal(mem)
	say("")
	row("radio", valS.Render(portName))
	row("from", valS.Render(filepath.Base(file)))
	if kind == calBroken {
		warnLine("the calibration on the radio: " + why)
		row("loads", "the whole transmit power calibration in the backup")
	} else if d := calDiff(mem, src); len(d) > 0 {
		for _, l := range d {
			row(l[0], l[1])
		}
	} else {
		row("changes", "no transmit power, only bytes this firmware doesn't use")
	}
	row("keeps", "the channels, the settings and everything else")
	warnLine("only from a backup of this same radio: each one's table is its own, and tdh3 can't tell them apart")
	if kind != calBroken && !replace {
		return errors.New("the radio has a calibration that works, so nothing was written (--replace puts the backup's over it)")
	}
	if ask {
		end := watchStop()
		err := enter(ambS.Render("Enter") + " loads it" + noteS.Render(", Ctrl-C stops"))
		end()
		if err != nil {
			return err
		}
	}
	got, took, err := loadCal(p, calOwnMsg(want))
	switch {
	case err != nil && !took:
		return errors.New("the radio didn't take it: put on the newest firmware for the TD-H8, then run this again")
	case err != nil:
		return fmt.Errorf("written, but it couldn't be read back to check: don't transmit, run this again; the radio's old memory is in %s: %w", path, pcLinkErr(err))
	case !took && bytes.Equal(got, calBytes(mem)):
		return errors.New("nothing was written: the firmware on the radio can't do this, or the cable spoiled the message. Run this again, with the newest firmware for the TD-H8 on it")
	case !bytes.Equal(got, want):
		return fmt.Errorf("the calibration didn't read back right: don't transmit, run this again; the radio's old memory is in %s", path)
	}
	okLine("the calibration is back on the radio and checked; the radio restarts with it")
	return nil
}

func calRestoreCmd(port *string) *cobra.Command {
	var yes, replace bool
	c := &cobra.Command{
		Use:   "restore FILE",
		Short: "Put a TD-H8's own TX power calibration back from a backup of that radio",
		Long: "For a TD-H8 whose transmit power calibration was lost or changed. FILE is a tdh3 eeprom backup\n" +
			"of the same radio, from when its calibration was good. Over PC LINK (MENU, 4 8, MENU): saves the\n" +
			"whole radio to backups/td-h8-DATE-TIME.bin in the current folder first, shows what would change and\n" +
			"waits for Enter, then reads the table back. The radio restarts with it. The channels and settings\n" +
			"stay. A calibration that works is left alone unless --replace.\n\n" +
			"Never use another radio's backup: each radio's table is its own, and tdh3 can't tell them apart.",
		Args: cobra.ExactArgs(1),
		RunE: func(_ *cobra.Command, args []string) error { return runCalRestore(*port, args[0], replace, !yes) },
	}
	c.Flags().BoolVarP(&yes, "yes", "y", false, "don't wait for Enter")
	c.Flags().BoolVar(&replace, "replace", false, "also over a calibration that works")
	return c
}
