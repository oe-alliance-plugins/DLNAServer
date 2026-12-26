# The screens, loaded when the plugin is opened.
from os import listdir
from os.path import isdir, normpath
from re import compile as compileRegex
from socket import AF_INET, SOCK_DGRAM, gethostname, socket

from enigma import eTimer
from twisted.internet.threads import deferToThread

from Components.ActionMap import HelpableActionMap
from Components.config import ConfigSelection, ConfigText, ConfigYesNo, NoSave, config
from Components.Label import Label
from Components.Sources.StaticText import StaticText
from Screens.HelpMenu import HelpableScreen
from Screens.LocationBox import LocationBox
from Screens.MessageBox import MessageBox
from Screens.Screen import Screen
from Screens.Setup import Setup

from . import PluginLanguageDomain, _, __version__, ngettext
from .minidlna import MiniDlnaConf, daemon


class DLNAServerSetup(Setup):
	isClosed = True  # Enigma2 clears the attributes of a closed screen, then this one is seen.
	DATABASE_PATH = compileRegex(r"^/[\w./+-]*$")  # MiniDLNA gives it to a shell without quotes.
	NO_MEDIA = ["/bin", "/boot", "/dev", "/etc", "/lib", "/proc", "/sbin", "/sys", "/usr", "/var"]

	def __init__(self, session):
		self.cfg = config.plugins.dlnaserver
		self.conf = MiniDlnaConf()
		self.isClosed = False
		self.state = ""
		self.readConf()
		# The language domain without a keyword: updatepot.sh searches the sources for its assignment.
		Setup.__init__(self, session, "DLNAServer", "Extensions/DLNAServer", PluginLanguageDomain)
		self["key_yellow"] = StaticText()
		self["key_blue"] = StaticText(_("Rescan"))
		self["key_info"] = StaticText(_("INFO"))  # Shown by skins that have a place for it.
		self["dlnaServerActions"] = HelpableActionMap(self, ["ColorActions", "InfoActions"], {
			"info": (self.openInfo, _("Status and information")),
			"yellow": (self.startStop, _("Start or stop the server")),
			"blue": (self.askRescan, _("Search all files again"))
		}, prio=-1)
		self.onLayoutFinish.append(self.showState)

	def readConf(self):
		cfg, conf = self.cfg, self.conf
		mediaDirs = conf.getMediaDirs()
		self.managed = {}  # The entries of media_dir that belong to an item.
		for key, wanted in (("folder", ("", "AVP")), ("video", ("V",)), ("music", ("A",)), ("picture", ("P",))):
			self.managed[key] = next((x for x in mediaDirs if "".join(sorted(x[0])) in wanted), None)
		self.others = [x for x in mediaDirs if x not in self.managed.values()]
		separate = not self.managed["folder"] and any(self.managed.values())
		if not separate:  # Then these are further folders.
			self.others = [x for x in mediaDirs if x != self.managed["folder"]]
		cfg.name = NoSave(ConfigText(default=conf.get("friendly_name") or gethostname(), fixed_size=False))
		cfg.mode = NoSave(ConfigSelection(default="separate" if separate else "one", choices=[("one", _("One folder for everything")), ("separate", _("Separate folders"))]))
		for key, entry in self.managed.items():
			setattr(cfg, key, NoSave(ConfigText(default=entry[1] if entry else "", fixed_size=False)))
		cfg.root = self.selection(conf.get("root_container"), [("B", _("Folders")), (".", _("Categories")), ("V", _("Movies")), ("M", _("Music")), ("P", _("Pictures"))])
		cfg.boot = NoSave(ConfigYesNo(default=daemon.getAutostart()))
		cfg.inotify = NoSave(ConfigYesNo(default=conf.get("inotify").lower() in ("yes", "true", "1")))
		cfg.interface = self.selection(conf.get("network_interface"), [("", _("All"))] + [(x, x) for x in self.interfaces()])
		cfg.database = NoSave(ConfigText(default=conf.get("db_dir"), fixed_size=False))
		cfg.loglevel = self.selection(conf.getLogLevel(), [("", _("Default"))] + [(x, x) for x in conf.LOG_LEVELS])
		cfg.logdir = NoSave(ConfigText(default=conf.get("log_dir"), fixed_size=False))
		self.stored = (cfg.name, cfg.mode, cfg.folder, cfg.video, cfg.music, cfg.picture, cfg.root, cfg.inotify, cfg.interface, cfg.database, cfg.loglevel, cfg.logdir)  # The items in minidlna.conf.
		self.directories = (cfg.folder, cfg.video, cfg.music, cfg.picture, cfg.database, cfg.logdir)
		self.mediaDirectories = {"folder": "", "video": "V", "music": "A", "picture": "P"}

	def selection(self, value, choices):
		"""Keeps a value that is not one of the choices."""
		if value not in [x[0] for x in choices]:
			choices = [*choices, (value, value)]
		return NoSave(ConfigSelection(default=value, choices=choices))

	def interfaces(self):
		try:
			result = sorted([x for x in listdir("/sys/class/net") if x.startswith(("eth", "wlan", "ra", "br", "bond", "en"))])
		except OSError:
			result = []
		return result

	def showState(self):
		"""The state of the server is shown in the line above the description."""
		if self.isClosed:
			return
		running = daemon.isRunning()
		if not daemon.isInstalled():
			text = _("MiniDLNA is not installed.")
		elif daemon.busy:
			text = _("Please wait...")
		else:
			text = _("The server is running.") if running else _("The server is stopped.")
		self.state = text
		self["key_yellow"].setText(_("Stop") if running else _("Start"))
		self.setFootnote(None)

	def formatItemDescription(self, item, itemDescription, *args):
		"""Without the default value: that is the current one here."""
		return itemDescription

	def setFootnote(self, footnote):
		"""Called for each selected item too, the state itself is only read in showState()."""
		Setup.setFootnote(self, self.state if footnote is None and self.state else footnote)

	def keySelect(self):
		current = self["config"].getCurrent()
		if current and len(current) > 1 and current[1] in self.directories:
			path = current[1].value
			self.session.openWithCallback(self.directorySelected, LocationBox, text=_("Select the folder"), currDir=f"{normpath(path)}/" if isdir(path) else "/media/", inhibitDirs=self.NO_MEDIA if current[1] is not self.cfg.database and current[1] is not self.cfg.logdir else None)
		else:
			Setup.keySelect(self)

	def directorySelected(self, path):
		if path:
			self["config"].getCurrent()[1].value = normpath(path)
			self["config"].invalidateCurrent()
			self.changedEntry()

	def newMediaDirs(self):
		keys = ("folder",) if self.cfg.mode.value == "one" else ("video", "music", "picture")
		result = []
		for key in keys:
			path = getattr(self.cfg, key).value.strip()
			if path:
				old = self.managed[key]
				result.append(old if old and old[1] == path else (self.mediaDirectories[key], normpath(path)))
		return result + [x for x in self.others if x not in result]

	def check(self):
		"""The first problem or an empty text."""
		cfg = self.cfg
		selected = self.newMediaDirs()
		missing = [x[1] for x in selected if x not in self.conf.getMediaDirs() and not isdir(x[1])]  # A known drive can be off.
		database = cfg.database.value.strip()
		result = ""
		if not cfg.name.value.strip():
			result = _("The server needs a name.")
		elif not selected:
			result = _("Select at least one folder.")
		elif missing:
			result = _("This folder does not exist: %s") % missing[0]
		elif database != self.conf.get("db_dir"):
			if not self.DATABASE_PATH.match(database):
				result = _("The path of the database can only have letters, digits and - _ . +")
			elif not isdir(database):
				result = _("This folder does not exist: %s") % database
			elif not daemon.isWritable(database):
				result = _("This folder is write-protected: %s") % database
		if not result and cfg.loglevel.value not in ("", "off") and cfg.logdir.value.strip() != self.conf.get("log_dir") and not isdir(cfg.logdir.value.strip()):
			result = _("This folder does not exist: %s") % cfg.logdir.value
		return result

	def write(self):
		"""Writes the changed items to minidlna.conf. Returns the error or an empty text."""
		cfg, conf = self.cfg, self.conf
		conf.load()  # It can have been changed in the meantime.
		before = conf.lines[:]
		conf.setMediaDirs(self.newMediaDirs())
		if cfg.loglevel.isChanged():
			conf.setLogLevel(cfg.loglevel.value or "warn")
		for key, item, value in (
			("friendly_name", cfg.name, " ".join(cfg.name.value.split())),
			("root_container", cfg.root, cfg.root.value),
			("inotify", cfg.inotify, "yes" if cfg.inotify.value else "no"),
			("network_interface", cfg.interface, cfg.interface.value),
			("db_dir", cfg.database, cfg.database.value.strip()),
			("log_dir", cfg.logdir, cfg.logdir.value.strip())
		):
			if item.isChanged():
				conf.set(key, value)
		self.confChanged = conf.lines != before
		return conf.save() if self.confChanged else ""

	def store(self):
		"""Checks and writes the settings. Returns False if that is not possible."""
		problem = self.check() or self.write()
		if problem:
			self.session.open(MessageBox, problem, MessageBox.TYPE_ERROR, timeout=10)
		else:
			for item in self.stored:
				item.default = item.value  # These are the saved values now, the screen can stay open.
			self.manipulatedItems = [x for x in getattr(self, "manipulatedItems", []) if x[1].isChanged()]  # OpenViX asks for these at the end.
		return not problem

	def keySave(self):
		if self.isBusy() or not self.store():
			return
		session = self.session
		commands = [daemon.autostartCommand(self.cfg.boot.value)] if self.cfg.boot.isChanged() else []
		if self.confChanged and daemon.isRunning():
			commands += daemon.restartCommands()  # It reads the file only at its start.
		if commands:
			def finished(output):
				if commands[-1][-1] == "start" and not daemon.isRunning():
					session.open(MessageBox, f"{_('The server does not start.')}\n\n{output[-500:]}", MessageBox.TYPE_ERROR, timeout=15)

			daemon.run(commands, finished)
		self.close()

	def isBusy(self):
		if daemon.busy:
			self.session.open(MessageBox, _("Please wait, the server is just being started or stopped."), MessageBox.TYPE_INFO, timeout=5)
		return daemon.busy

	def startStop(self):
		if not self.isInstalled() or self.isBusy():
			return
		if daemon.isRunning():
			daemon.stop(self.commandFinished)
		elif self.store():
			daemon.start(self.started)
		self.showState()

	def isInstalled(self):
		installed = daemon.isInstalled()
		if not installed:
			self.session.open(MessageBox, _("MiniDLNA is not installed."), MessageBox.TYPE_ERROR, timeout=10)
		return installed

	def askRescan(self):
		if self.isInstalled() and not self.isBusy():
			self.session.openWithCallback(self.rescan, MessageBox, _("Search all files again? The server is started again for it. With many files this takes some time."), MessageBox.TYPE_YESNO)

	def rescan(self, answer):
		if answer and not self.isBusy() and self.store():
			daemon.rescan(self.started)
			self.showState()

	def started(self, output):
		if not daemon.isRunning() and not self.isClosed:
			self.session.open(MessageBox, f"{_('The server does not start.')}\n\n{output[-500:]}", MessageBox.TYPE_ERROR, timeout=15)
		self.commandFinished()

	def commandFinished(self, output=""):
		self.showState()

	def openInfo(self):
		self.session.open(DLNAServerInfo)


class DLNAServerInfo(Screen, HelpableScreen):
	REFRESH = 5  # seconds
	MAX_DIRS = 5  # More do not fit.

	skin = """
	<screen name="DLNAServerInfo" position="center,center" size="960,560" resolution="1280,720" title="DLNA Server Info">
		<widget name="names" position="20,10" size="240,490" font="Regular;20" />
		<widget name="values" position="270,10" size="670,490" font="Regular;20" />
		<eLabel position="20,548" size="230,4" backgroundColor="#c00000" />
		<widget source="key_red" render="Label" position="20,513" size="230,32" font="Regular;20" halign="center" valign="center" />
	</screen>"""

	isClosed = True  # Enigma2 clears the attributes of a closed screen, then this one is seen.

	def __init__(self, session):
		Screen.__init__(self, session)
		HelpableScreen.__init__(self)
		self.isClosed = False
		self.setTitle(_("DLNA Server Info"))
		self.conf = MiniDlnaConf()
		self.version = ""
		self.counts = {}
		self.size = None
		self.missing = []
		self.loading = False
		self.running = False
		for name in ("names", "values"):
			self[name] = Label()
		self["key_red"] = StaticText(_("Close"))
		self["actions"] = HelpableActionMap(self, ["OkCancelActions", "ColorActions"], {
			"ok": (self.close, _("Close")),
			"cancel": (self.close, _("Close")),
			"red": (self.close, _("Close"))
		}, prio=-1)
		self.timer = eTimer()
		self.timer.callback.append(self.refresh)
		self.onClose.append(self.timer.stop)
		self.onLayoutFinish.append(self.readVersion)

	def readVersion(self):
		self.refresh()
		if daemon.isInstalled() and not daemon.busy:
			daemon.version(self.gotVersion)

	def gotVersion(self, output):
		if not self.isClosed:
			self.version = output.replace("Version", "").strip()
			self.showInfo()

	def refresh(self):
		self.running = daemon.isRunning()
		self.showInfo()
		if not self.loading:
			self.loading = True
			folder = "" if self.size and not self.counts.get("scan") else self.conf.get("db_dir")  # Many covers take time, not each time.
			deferToThread(self.read, self.conf.get("port") if self.running else "", folder, self.conf.getMediaDirs()).addCallbacks(self.gotCounts, self.readFailed)
		self.timer.start(self.REFRESH * 1000, True)

	@staticmethod
	def read(port, folder, mediaDirs):
		counts = daemon.readCounts(port) if port else {}
		return counts, daemon.databaseSize(folder) if folder else None, [x[1] for x in mediaDirs if not isdir(x[1])]

	def gotCounts(self, result):
		if not self.isClosed:
			self.loading = False
			self.counts, size, self.missing = result
			self.size = size or self.size
			self.showInfo()

	def readFailed(self, failure):
		print(f"[DLNAServer] {failure.getTraceback()}")
		self.loading = False

	def address(self):
		connection = socket(AF_INET, SOCK_DGRAM)  # Nothing is sent, it only selects the interface.
		try:
			connection.connect(("239.255.255.250", 1900))
			result = connection.getsockname()[0]
		except OSError:
			result = ""
		finally:
			connection.close()
		return result

	def showInfo(self):
		conf = self.conf
		kinds = {"V": _("Movies"), "A": _("Music"), "P": _("Pictures")}
		if not daemon.isInstalled():
			state = _("MiniDLNA is not installed.")
		elif not self.running:
			state = _("The server is stopped.")
		elif self.counts.get("scan"):
			state = _("The server is running and searches for files.")
		else:
			state = _("The server is running.")
		address = self.address()
		lines = [
			(_("Status"), state),
			(_("Server name"), conf.get("friendly_name")),
			(_("Address"), f"{address}:{conf.get('port')}" if address else ""),
			(_("Start with the box"), _("Yes") if daemon.getAutostart() else _("No"))
		]
		mediaDirs = conf.getMediaDirs()
		for number, (types, path) in enumerate(mediaDirs[:self.MAX_DIRS]):
			kind = f"  ({', '.join([kinds[x] for x in types])})" if types else ""
			missing = f"  - {_('not found')}" if path in self.missing else ""
			lines.append((_("Shared folders") if number == 0 else "", f"{path}{kind}{missing}"))
		further = len(mediaDirs) - self.MAX_DIRS
		if further > 0:
			lines.append(("", ngettext("and %d more", "and %d more", further) % further))
		lines.append((_("Files"), ", ".join([f"{kinds[x]}: {self.counts[y]}" for x, y in (("V", "video"), ("A", "audio"), ("P", "image")) if y in self.counts])))
		database = conf.get("db_dir")
		if self.size:
			database = f"{database}  ({self.size[0] / 1000000:.1f} MB, {_('free')}: {self.size[1] / 1000000:.0f} MB)"
		lines += [
			(_("Database"), database),
			("", ""),
			(_("Version"), __version__),
			("MiniDLNA", self.version),
			(_("License"), "GNU GPL"),
			(_("Authors"), "Vu+, OE-Alliance"),
			(_("Contributors"), "jbleyel, Masta2002"),
			(_("Translators"), "mosad (ar), Manfred Aabye (de), mapi68 (it), Vytenis P. (lt),"),
			("", "Rob van der Does (nl), nunigaia (pt), litvcom (ru, uk)"),
			(_("Source code"), "github.com/oe-alliance-plugins/DLNAServer")
		]
		self["names"].setText("\n".join([x[0] for x in lines]))
		self["values"].setText("\n".join([x[1] for x in lines]))
