# Updating the firmware

## Quick reference

| I want to… | Do |
|---|---|
| Get the flasher | Download the one for your computer from the newest release: the firmware is inside it ([below](#get-the-flasher)) |
| Flash the first time (radio still on TIDRADIO's firmware) | Open the flasher, then switch the radio off, hold **PTT** and switch it on, let go after 2 s |
| Update to the newest release | Open the flasher: it updates itself first ([below](#updating-the-flasher)). Or `tdh3 update` |
| Flash new firmware | Radio on with REMOTE on: open the flasher, then press and hold **PTT** when it says so; let go at **flash mode** |
| Flash with the radio off (or REMOTE off) | `tdh3 flash`, then switch the radio off, hold **PTT** and switch it on, let go after 2 s |
| Flash the receive-only build | `tdh3 flash --rx` |
| Update and flash the receive-only build | `tdh3 update --rx` |
| Flash some other image | `tdh3 firmware flash FILE` |
| See the version before flashing | Set **MENU**, **4** **9** (REMOTE) to ON and leave the radio on |
| The flasher keeps saying **plug the radio's USB-C cable into the computer** | Check the cable carries data; on a TD-H3 Plus it never finds one: this firmware is for the TD-H3 only |
| Flash with two radios plugged in | The flasher lists them, numbered: type the number of the one to flash |
| `no answer from flash mode` | Switch off, hold **PTT**, switch on again |
| `no good answer in 25 tries`, or `lost the radio's cable` | Use another cable, or a USB port on the computer itself instead of a hub, and flash again |
| Check the version afterwards | **MENU**, **5** **4** (VERSION) |
| Back up the radio first | **MENU**, **4** **8** (PC LINK), **MENU**, then `tdh3 eeprom backup my-radio-backup.bin` |
| Reset every setting to its default | **MENU**, **4** **8** (PC LINK), **MENU**, then `tdh3 reset` ([below](#resetting-every-setting-to-its-default)) |
| Restore a backup to the radio | **MENU**, **4** **8** (PC LINK), **MENU**, then `tdh3 restore my-radio-backup.bin` ([The tdh3 program](The-tdh3-Program#restoring-a-backup)) |
| Restore settings from a backup | **MENU**, **4** **8** (PC LINK), **MENU**, then `tdh3 settings restore my-radio-backup.bin` ([below](#saving-and-restoring-your-settings)) |
| Copy channels from another radio | [Channels and scanning](Channels-and-Scanning#copy-channels-from-another-radio): `tdh3 channels copy FILE` |
| Get just the `.bin` files | `tdh3 firmware extract my-folder` saves both builds there |
| Go back to TIDRADIO's firmware | `tdh3 firmware flash H3_250317.BIN` ([below](#going-back-to-tidradios-firmware)) |
| `refusing v0.55.2-3: not a release` | That build isn't a numbered release: flash a release, or add `--force` for a test build |

Your channels and settings are kept: flashing only replaces the program, never the memory that
holds your list. (Coming from a version before 0.50.0, the menu settings go back to their defaults
once, with slots A and B on your first two channels; the channels stay.) The bootloader that does the flashing can't be overwritten, so a bad flash is
always recoverable by flashing again.

## Get the flasher

Download the flasher for your computer. It's the only file you need: each release's flasher
carries that release's firmware.

| Computer | Download |
|---|---|
| Windows | [tdh3.exe](https://github.com/limehawk/td-h3-fw/releases/latest/download/tdh3.exe) |
| Mac with an Apple chip (M1 or newer) | [tdh3-macos-apple.zip](https://github.com/limehawk/td-h3-fw/releases/latest/download/tdh3-macos-apple.zip) (double-click it to unzip) |
| Mac with an Intel chip | [tdh3-macos-intel.zip](https://github.com/limehawk/td-h3-fw/releases/latest/download/tdh3-macos-intel.zip) (double-click it to unzip) |
| Linux (most PCs) | [tdh3-linux-x64.tar.gz](https://github.com/limehawk/td-h3-fw/releases/latest/download/tdh3-linux-x64.tar.gz) |
| Raspberry Pi (64-bit Raspberry Pi OS) | [tdh3-linux-arm64.tar.gz](https://github.com/limehawk/td-h3-fw/releases/latest/download/tdh3-linux-arm64.tar.gz) |

The first time you open it, your computer may stop it, because it's a program from the internet
that isn't signed by Microsoft or Apple:

- **Windows**: if Edge stops the download ("isn't commonly downloaded"), click **...**, **Keep**,
  **Show more**, **Keep anyway**. When you open it, Windows may say it protected your PC: click
  **More info**, then **Run anyway**. (With Smart App Control on, Windows blocks programs that
  aren't signed and offers no way past; use another computer.)
- **Mac**: Safari may have unzipped it already. The first time, the Mac says it can't check the
  flasher: go to **System Settings**, **Privacy & Security**, scroll down and click **Open
  Anyway**, confirm with your password, and open the flasher again. It opens in Terminal.
- **Linux** unpacks in a terminal in its folder (`cd ~/Downloads`): `tar xf tdh3-linux-*.tar.gz`,
  then `./tdh3`. If it says **permission
  denied** for the cable, run `sudo usermod -aG dialout $USER` once (`uucp` on Arch), then log out
  and back in. If it never finds the cable on Ubuntu, the braille-display service has taken it:
  `sudo apt remove brltty`.

Windows and recent Macs know the radio's USB cable by themselves; on an older Windows, if no radio
is found, install the CH340 driver from the cable chip's maker (WCH).

In a terminal, type `.\tdh3.exe` on Windows and `./tdh3` on a Mac or Linux where these pages say
`tdh3`. Opening the flasher (a double-click)
and typing `tdh3 flash` do the same thing.

## Flash

1. Connect the radio's USB-C port to the computer.

   **The first time**, while the radio still has TIDRADIO's firmware, it doesn't matter whether
   the radio is on: in step 3 you'll switch it off and on with **PTT** held.

   **Once it has this firmware**, leave the radio on, with MENU → REMOTE (item 49) on: the flasher
   can then tell you which version it runs now, and you won't need to switch the radio off and on
   to flash it.

   ![REMOTE switched on](img/remote.png)

2. Open the flasher: double-click it (or type `tdh3 flash` in a terminal). It finds the radio's
   cable by itself and puts on the firmware it carries, the full build that can transmit
   (`tdh3 flash --rx` puts on the receive-only one), whatever other `.bin` files are in the folder;
   `tdh3 firmware flash FILE` puts on any other image. It draws the radio
   tower (the same one the radio shows when it starts), says which cable, which version it's about
   to put on and what the radio runs now, beside the tower:

   ```
   radio      /dev/ttyUSB0
   flashing   v0.60.0  full (transmit)
   image      td-h3-fw-0.60.0.bin (built in)  1665 blocks  52.0 KB

   [ok] radio found, running v0.59.7
   ```

   With TIDRADIO's firmware on the radio (or REMOTE off) the fourth line says **radio not
   answering (off, or REMOTE off): you'll switch it on holding PTT next** instead: that's normal.
   An older flasher says the same to a radio with newer firmware, which talks over the cable
   faster than it knows; it still flashes, the switch-on-holding-PTT way.

   It flashes only numbered releases (`0.55.2`) and TIDRADIO's own images. A build made between
   releases (`0.55.2-3`, or one with a `+`) is refused before anything is shown, with
   `refusing ...: not a release`; `tdh3 flash --force` flashes it anyway, for testing.

   With two or more radio cables plugged in, it first lists them, numbered, with what each radio
   says (**running v0.59.7**, **in flash mode** or **not answering**), and you type the number of
   the one to flash. Not sure which is which? Unplug the others and start again.

   Then it saves the radio's whole memory in a `backups` folder, if it can, and looks at the
   [power calibration](#the-power-calibration) in it.

   Nothing on the radio changes until you hold PTT in the next step, so there's nothing to confirm
   here. (In a script, `tdh3 flash --yes` waits for the radio as long as it takes; it can't ask which
   radio, so with several cables give it one with `-p`, as in `tdh3 -p /dev/ttyUSB1 flash`;
   `-p COM4` on Windows.)
3. **Press and hold PTT when the flasher says so.** With REMOTE on, the flasher gets the radio
   ready and says **press and hold PTT now**, and waits as long as you need. Press **PTT** (the big
   key on the side you talk with) and keep holding it. The radio restarts and its screen goes dark:
   it is in flash mode, ready for the new firmware. It doesn't transmit. Let go once the flasher
   says **flash mode**. Side key 1 (the small side key) works the same way.

   If the radio was off, had REMOTE off or still has TIDRADIO's firmware, the flasher asks for the
   old way instead: **switch the radio off, then hold PTT and switch it on.** Keep holding about 2 seconds, then let go. Either side
   key works instead of PTT, on any TD-H3, stock firmware too; one key is enough.
   The screen stays dark; that's normal. If the radio starts up as usual instead (the tower and
   the home screen), it missed flash mode: let go of PTT and try again.
   With this firmware it won't transmit while you hold PTT from switching on; the bottom line
   says **PTT HELD: LET GO**.

   ![PTT HELD: LET GO](img/ptthold.png)

4. The tower in the flasher's window acts out each step (the radio's own screen stays dark): waves out of the tip while it listens for
   the radio, a dim band wiping down the mast while the radio erases, then the mast filling amber
   from the ground up as the new firmware goes on (about 10 seconds; the percent and time left are
   beside it). Under them a band scope, like a transceiver's, lights up from the left as the firmware
   goes on, with a waterfall of the last moments below it; it's a picture of the progress, not a
   reading of any signal. When it's all on, the tower turns green and a last wave goes out. The radio restarts
   into the new firmware, and once it answers the screen says it's running:

   ![The flasher at work: it waits for PTT, the radio erases, the new firmware goes on, and the radio runs it](img/flash.gif)

   **Ctrl-C** stops it at any step. Before the radio starts erasing nothing on it has changed;
   after that it stays in flash mode with its screen dark, so run `tdh3 flash` again.

   Opened with a double-click, the window closes by itself once the new firmware is running. If there's
   an error or a warning to read, it stays open until you press a key. It all stays in the window you started it in: nothing scrolls. In a window too small for it,
   or piped into a file, it prints plain lines with a bar instead.

### The power calibration

Each radio has a small table in its memory that tells it how hard to drive its transmitter. Without
it this firmware won't transmit ([TX BLOCKED](Transmitting#tx-blocked)). Flashing this firmware
never touches the table, but some other firmware writes over it. So keep a backup from before you
try any other firmware. The flasher makes one whenever it can read the radio:

| The radio | What the flasher does |
|---|---|
| Switched on, with TIDRADIO's firmware | Saves a backup |
| In PC LINK (**MENU**, **4** **8**, **MENU**), with this firmware | Saves a backup |
| REMOTE on, with this firmware | Can't read it: says **calibration not saved** |
| Off, or in flash mode | Can't read it: says **calibration not saved** |
| With some other firmware | May not be able to read it: says **calibration not saved** |

After **calibration not saved** you can stop with **Ctrl-C**, do what it says and start again, or
just go on with the flash.

When it has a backup it says what it found:

- **TIDRADIO's standard table**: the one TIDRADIO's own firmware writes on a blank radio. Keep the
  file.
- **isn't TIDRADIO's standard table**: it could be a table tuned for your radio, or one that other
  firmware changed. The flasher can't tell, so don't count on it as the original.
- **NOT the factory calibration**: the table is missing or holds something else. Keep any older
  backup you have. With none, flash, then run [`tdh3 calibration reset`](Transmitting#tx-blocked).

In the last two cases it waits for **Enter** before going on. With `--yes`, or `tdh3 firmware flash IMAGE`, it only says so.
If it can read the radio but can't save the file, it stops and flashes nothing.

If the radio was already in flash mode when you started (left there by an earlier try), the flasher
says **radio found, in flash mode** and goes straight on. If the radio stops answering in flash
mode for 10 seconds, the flasher says **no answer from flash mode**: switch the radio off, hold
PTT and switch it on (the old way in step 3), and it carries on by itself:

```
  [ok] radio found, in flash mode
  [!!] no answer from flash mode
  [ok] flash mode
  [ok] erased
```

The radio checks each piece of the firmware as it stores it, and the flasher goes on only when the
radio says that piece is right. If a cable or USB hub spoils something on the way, the flasher sends
it again and tells you at the end how many pieces (blocks) that took:

```
  [!!] 3 of 1885 blocks resent: bad cable or hub
```

The flash is good, but a shorter cable, or a USB port on the computer itself, is the better choice
next time. If it says that blocks **reached the radio damaged: flash it again**, do that with
the radio plugged into the computer itself: the radio's own check can miss a wrong byte when many
pieces arrive damaged. If a piece doesn't get through in 25 tries, the flasher stops with **no good answer**.
The radio stays in flash mode with its screen dark, and nothing is broken: change the cable or the
port and flash again.

If the last line is amber instead of green, the flash went through but the radio didn't
answer over the cable (REMOTE off): check MENU → VERSION (item 54) yourself.

![The VERSION item](img/version.png)

Unplug the USB cable when you're done listening: plugged into a computer it puts noise on the
receiver and weak stations cut out.

## Updating the flasher

Once you have the flasher, it can fetch the next release by itself, so you don't have to download
it again. It needs the internet.

Each time you open the flasher it asks GitHub whether there's a newer release. If there is, it
updates itself and goes straight on to flash the new firmware, all in the same window. You see one line:

```
Updating to 0.72.0  ██████████████████████████████  100%
```

It checks the download before using it. With no internet, or nothing newer, it goes straight on
with the version it has; if the update fails, it says why and does the same. To flash the version it
has without looking, use `tdh3 flash --force`; `tdh3 flash --yes` and `tdh3 firmware flash FILE` don't
look either.

### With `tdh3 update`

`tdh3 update` does the same from a terminal:

1. Plug the radio in and leave it on with REMOTE on, as in [Flash](#flash), step 1.
2. In a terminal in the flasher's folder, type `tdh3 update` (`.\tdh3.exe update` on
   Windows, `./tdh3 update` on a Mac or Linux).
3. It asks GitHub which release is the newest. If your flasher is that release, it says
   **up to date** and stops: there's nothing to do.
4. Otherwise it downloads the newest flasher for your computer and checks it. Every release is
   signed, and the flasher checks that signature and the download's checksum before it changes
   anything: a download that is damaged or was changed by someone else is refused, and your
   flasher stays as it was.
5. The new flasher takes the old one's place, under the same name, and flashes the firmware it
   carries. From here it's [Flash](#flash), step 3: press and hold **PTT** when it says so.

`tdh3 update --rx` flashes the receive-only build, as `tdh3 flash --rx` does.
`tdh3 update --no-flash` only replaces the flasher; flash later with `tdh3 flash`. With several
radio cables, `-p` picks one, as for flashing: `tdh3 -p COM4 update`.

What it may say:

- **up to date**: you have the newest release.
- **built from source**: a flasher you built yourself never counts as up to date, so it fetches
  the newest release's.
- **isn't signed** or **doesn't match its checksum**: the download wasn't the release's own file.
  Nothing was changed; try again later, or download the flasher as in [Get the flasher](#get-the-flasher).
- **can't replace**: the flasher is in a folder you can't write to. Move it to a folder of your own
  (your Downloads folder) and run it from there, or download the new one yourself.
- **Unknown command "update"**: your flasher is older than this command. Download the new one once,
  as in [Get the flasher](#get-the-flasher).

On Windows the old flasher stays beside the new one as `tdh3.old.exe` until you next open the
flasher, which deletes it.

If `tdh3 update` says the release **has no** file for your computer, your flasher is from v0.63 or v0.64, before the downloads were renamed. [Download the new flasher](#get-the-flasher) by hand this once; after that `tdh3 update` works again.

## Resetting every setting to its default

`tdh3 reset` resets every menu setting to the way it was when the firmware was new, with slots
A and B on your first two channels. Your memory channels and FM radio presets stay. The radio's factory
transmit calibration is never touched. Flashing doesn't do this: it keeps your settings.

1. Switch the radio on and plug it into the computer with its USB-C cable.
2. On the radio: press **MENU**, type **4** **8** (PC LINK), press **MENU**. The screen says
   *waiting for computer*.

   ![PC LINK waiting for a computer](img/pclink.png)

3. On the computer, in a terminal in the flasher's folder:
   ```bash
   tdh3 reset
   ```
   It shows what it will reset and what it keeps, then waits. Press **Enter**.
4. The radio restarts by itself and comes back on its home screen with every setting at its
   default. The last line on the computer says *the radio restarted with every default*.

If it says *the radio didn't answer*, the radio isn't in PC LINK: do step 2 again and rerun.
If it says *switch the radio off and on now, without pressing V/M*, the radio has older firmware
that doesn't restart by itself: switch it off and on, without pressing **V/M** first (V/M would
save the old settings back).

To empty the channel list too, so the radio starts completely fresh: `tdh3 reset --channels`.

`tdh3 reset` saves the whole radio first, in a `backups` folder inside the folder the terminal is
in, and prints the file's name. To go back, restore that file
([below](#saving-and-restoring-your-settings)).

## Saving and restoring your settings

A backup holds every menu setting, so you can try things and restore your own setup in one go,
or copy your settings onto a second TD-H3.

1. **Save them.** Radio in PC LINK (**MENU**, **4** **8**, **MENU**), then:
   ```bash
   tdh3 eeprom backup my-radio-backup.bin
   ```
   It says *saved*. The file is in the folder the terminal is in. Give each backup its own name:
   a file with the same name is never replaced (it says so and saves nothing). Press **V/M** on
   the radio when it's done.
2. **Restore them, any time later.** Radio in PC LINK again, then:
   ```bash
   tdh3 settings restore my-radio-backup.bin
   ```
   It shows what it will do, then waits. Press **Enter**. The radio restarts by itself with the
   settings from the backup. The last line on the computer says *the radio restarted with them*.

Only the settings are restored: the memory channels on the radio stay as they are, and the radio's
own factory calibration is never written, even when the backup comes from another radio. To restore
the whole backup, channels, CALL ID and DTMF codes too, use `tdh3 restore my-radio-backup.bin`. Everything about backups,
including the ones `tdh3` makes by itself: [The tdh3 program](The-tdh3-Program#backups). The messages and what to do about them are the
same as for `tdh3 reset` above.

## Going back to TIDRADIO's firmware

Download the TD-H3 firmware from TIDRADIO's firmware page,
https://tidradio.com/pages/tidradio-firmware, and unzip it: it holds `H3_250317.BIN`. Put that file
beside the flasher and open a terminal there.

**Back up first** (**MENU**, **4** **8** (PC LINK), **MENU**, then):
```bash
tdh3 eeprom backup my-radio-backup.bin
```
This only reads: it never writes to the radio. Then flash it:

```bash
tdh3 firmware flash H3_250317.BIN
```

It starts as soon as it finds the radio, and asks you to switch the
radio off and on holding **PTT** as in step 3. It ends on an amber line (**the radio didn't
answer**): that's normal, because TIDRADIO's firmware doesn't talk back over the cable.
