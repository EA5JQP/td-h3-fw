// Before a flash: the radio's whole memory saved, its factory power calibration with it, when the
// firmware on it now lets the cable read it, and a word on whether that calibration looks like
// TIDRADIO's. It only reads. Flashing this firmware doesn't touch the calibration; other firmware
// can, and then a backup from before is the only copy of a table tuned for that radio.
package main

import (
	"errors"
	"fmt"
)

// radioState is what findRadio heard: the bootloader, or td-h3-fw with REMOTE on.
type radioState struct{ inFlash, running bool }

// waiting is a script's look for a radio that may not be on yet: silence says nothing, and answered
// runs once the radio does.
type waiting struct{ answered func() }

// keepCalibration saves and checks the calibration of the radio on portName; read: it could be read.
// ask: a table that isn't TIDRADIO's standard one waits for Enter. An error stops the flash: the
// radio could be read but the backup not kept.
func keepCalibration(portName string, st radioState, ask bool, w *waiting) (read bool, err error) {
	not := func(why string, how ...string) (bool, error) {
		if w == nil {
			warnLine("calibration not saved: " + why)
			for _, l := range how {
				say("     " + noteS.Render(l))
			}
		}
		return false, nil
	}
	switch {
	case st.inFlash:
		return not("the radio is in flash mode", "Save it first if you can: Ctrl-C, switch the radio", "off and on, start again.")
	case st.running: // REMOTE runs at another speed: PC LINK's hello would land as stray key bytes
		return not("REMOTE is on", "Save it first if you can: Ctrl-C, put the radio in", "PC LINK (MENU, 4 8, MENU), start again.")
	}
	p, err := openClone(portName)
	if err != nil {
		return false, err
	}
	hold(p)
	var sp *spinner
	ident, mem, err := backupTries(p, 3, func(n int) {
		if n == 0 { // it answers
			if w != nil {
				w.answered()
			}
			sp = spin("saving the radio's memory, its calibration too")
		}
	})
	sp.stop()
	p.Close()
	switch {
	case errors.Is(err, errNoHello):
		return not("the radio didn't answer", "Save it first if you can: Ctrl-C, switch the radio", "on (this firmware: PC LINK, MENU 4 8), start again.", "Some other firmware can't be read at all.")
	case err != nil:
		return not("reading the radio failed", err.Error())
	}
	if err := identFits(ident); err != nil {
		return true, err
	}
	path, err := saveBackup(ident, mem)
	if err != nil {
		return true, fmt.Errorf("the radio's memory couldn't be saved, so nothing was flashed: %w", err)
	}
	okLine("saved: " + path)
	switch k, why := checkCal(mem); {
	case k == calBroken && isH8(ident):
		warnLine("that is NOT the factory calibration:")
		say("     " + why)
		say("     An older backup of this radio? After the flash: tdh3 calibration restore FILE")
	case k == calOther && isH8(ident): // the one TD-H8 seen had its own, not the TD-H3's table
		okLine("calibration in it: the radio's own")
		return true, nil
	case k == calStandard:
		okLine("calibration in it: TIDRADIO's standard table")
		return true, nil
	case k == calBroken:
		warnLine("that is NOT the factory calibration:")
		say("     " + why)
		say("     No backup? After the flash: tdh3 calibration reset")
	default:
		warnLine("its calibration isn't TIDRADIO's standard table:")
		say("     this radio's own, or changed? tdh3 can't tell")
	}
	say("     Have an older backup? Keep that one safe.")
	if !ask || !keysOn {
		return true, nil
	}
	return true, enter(ambS.Render("Enter") + " goes on with the flash, Ctrl-C stops")
}

// waitAndSave looks for the radio until it answers REMOTE or is in flash mode. Between looks it
// tries save, until that has read the radio: one running TIDRADIO's firmware answers nothing else.
// Three times at most: other firmware takes the hello's bytes for commands of its own.
func waitAndSave(find func() (string, bool), save func() (bool, error)) (ver string, inFlash, saved bool, err error) {
	for tries := 0; ; tries++ {
		if ver, inFlash = find(); ver != "" || inFlash {
			return ver, inFlash, saved, nil
		}
		if !saved && tries < 3 {
			if saved, err = save(); err != nil {
				return "", false, saved, err
			}
		}
	}
}
