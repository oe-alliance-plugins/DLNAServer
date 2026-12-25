# The configuration file and the daemon of MiniDLNA. No screens here.
from glob import glob
from http.client import HTTPException
from os import listdir, remove, rename, statvfs, walk
from os.path import exists, getsize, join, realpath
from re import IGNORECASE, compile as compileRegex
from shutil import copymode
from urllib.request import ProxyHandler, build_opener

from Components.Console import Console


class MiniDlnaConf:
	"""minidlna.conf. Only the lines of changed options are touched, comments and everything else stay as they are."""

	FILE = "/etc/minidlna.conf"
	DEFAULTS = {"port": "8200", "db_dir": "/var/cache/minidlna", "log_dir": "/var/log", "inotify": "yes", "root_container": "."}
	LOG_SECTIONS = "general,artwork,database,inotify,scanner,metadata,http,ssdp,tivo"
	LOG_LEVELS = ("off", "fatal", "error", "warn", "info", "debug")
	MEDIA = compileRegex(r"^([AVP]+),(.*)$", IGNORECASE)
	JOINED = compileRegex(r"\s*,\s*(?=/)")

	def __init__(self):
		self.lines = []
		self.load()

	def load(self):
		try:
			with open(self.FILE, encoding="UTF-8", errors="surrogateescape") as conf:
				self.lines = conf.read().splitlines()
		except OSError as error:
			print(f"[DLNAServer] {error}")
			self.lines = []

	def save(self):
		"""Returns the error or an empty text."""
		path = realpath(self.FILE)
		temporary = f"{path}.new"
		result = ""
		try:
			with open(temporary, "w", encoding="UTF-8", errors="surrogateescape", newline="\n") as conf:
				conf.write("\n".join(self.lines) + "\n")
			if exists(path):
				copymode(path, temporary)
			rename(temporary, path)
		except OSError as error:
			print(f"[DLNAServer] {error}")
			result = str(error)
		return result

	def option(self, line):
		"""The name and the value of a line. The name is empty for comments and empty lines."""
		name, separator, value = line.partition("=")
		name = name.strip()
		return ("", "") if not separator or name.startswith("#") else (name, value.strip())

	def positions(self, key):
		return [x for x, line in enumerate(self.lines) if self.option(line)[0] == key]

	def commentPosition(self, key):
		"""The place for a new option: behind its commented line or at the end."""
		pattern = compileRegex(rf"^\s*#\s*{key}\s*=")
		found = [x for x, line in enumerate(self.lines) if pattern.match(line)]
		return found[-1] + 1 if found else len(self.lines)

	def get(self, key):
		positions = self.positions(key)
		return self.option(self.lines[positions[-1]])[1] if positions else self.DEFAULTS.get(key, "")

	def set(self, key, value):
		if value != self.get(key):
			positions = self.positions(key)  # MiniDLNA uses the last one.
			if not value:
				for position in positions:
					self.lines[position] = f"#{self.lines[position]}"
			elif positions:
				self.lines[positions[-1]] = f"{key}={value}"
			else:
				self.lines.insert(self.commentPosition(key), f"{key}={value}")

	def getMediaDirs(self):
		"""(types, path), types is empty for all kinds of files."""
		result = []
		for position in self.positions("media_dir"):
			value = self.option(self.lines[position])[1]
			match = None if exists(value) else self.MEDIA.match(value)  # The same order as in MiniDLNA.
			types, path = (match.group(1).upper(), match.group(2).strip()) if match else ("", value)
			# The setup of openATV writes several folders into one line, MiniDLNA does not know that.
			result += [(types, x) for x in ([path] if exists(path) else self.JOINED.split(path)) if x]
		return result

	def setMediaDirs(self, mediaDirs):
		if mediaDirs != self.getMediaDirs():
			positions = self.positions("media_dir")
			start = positions[0] if positions else self.commentPosition("media_dir")
			for position in reversed(positions):
				del self.lines[position]
			self.lines[start:start] = [f"media_dir={types},{path}" if types else f"media_dir={path}" for types, path in mediaDirs]

	def getLogLevel(self):
		"""The most detailed level, each section can have its own one. Empty: the default of MiniDLNA."""
		levels = [x for x in self.LOG_LEVELS if x in self.get("log_level").replace("=", ",").split(",")]
		return levels[-1] if levels else ""

	def setLogLevel(self, level):
		if level and level != self.getLogLevel():
			self.set("log_level", f"{self.LOG_SECTIONS}={level}")


class MiniDlnaDaemon:
	"""Starts and stops MiniDLNA in the background. The commands go on when the screen is closed."""

	NAME = "minidlna"
	DAEMON = "/usr/sbin/minidlnad"
	SCRIPT = "/etc/init.d/minidlna"
	UPDATE_RC = "/usr/sbin/update-rc.d"
	LINKS = "/etc/rc[2345].d/S*minidlna"
	COUNTS = {"video": "Video files", "audio": "Audio files", "image": "Image files"}

	def __init__(self):
		self.console = Console(binary=True)
		self.busy = False

	def isInstalled(self):
		return exists(self.DAEMON) and exists(self.SCRIPT)

	def isRunning(self):
		result = False
		for pid in [x for x in listdir("/proc") if x.isdigit()]:
			try:
				with open(join("/proc", pid, "comm"), encoding="UTF-8", errors="ignore") as comm:
					result = comm.read().strip() == "minidlnad"
			except OSError:  # It ended in the meantime.
				continue
			if result:
				break
		return result

	def run(self, commands, callback=None):
		"""Runs the commands one after the other and calls callback(output of all)."""
		def finished(data, retVal, extraArgs=None):
			output.append(data.decode("UTF-8", "ignore").strip())
			runNext()

		def runNext():
			if waiting:
				command = waiting.pop(0)
				self.console.ePopen((command[0], *command), finished)  # The name of the program is its first argument.
			else:
				self.busy = False
				if callback:
					callback("\n".join([x for x in output if x]))

		waiting, output = list(commands), []
		self.busy = True
		runNext()

	def start(self, callback=None):
		self.run([(self.SCRIPT, "start")], callback)

	def stop(self, callback=None):
		self.run([(self.SCRIPT, "stop")], callback)

	def restartCommands(self):
		return [(self.SCRIPT, "stop"), (self.SCRIPT, "start")]

	def rescan(self, callback=None):
		"""Builds the database again. That fails while the daemon runs."""
		self.run([(self.SCRIPT, "stop"), (self.DAEMON, "-R", "-f", MiniDlnaConf.FILE)], callback)

	def getAutostart(self):
		return bool(glob(self.LINKS))

	def autostartCommand(self, enable):
		return (self.UPDATE_RC, "-f", self.NAME, "defaults" if enable else "remove")

	def version(self, callback):
		self.run([(self.DAEMON, "-V")], callback)

	def readCounts(self, port):
		"""The numbers of the status page and if a scan is running (in a thread)."""
		result = {}
		try:
			with build_opener(ProxyHandler({})).open(f"http://127.0.0.1:{int(port)}/", timeout=5) as answer:
				page = answer.read(100000).decode("UTF-8", "ignore")
		except (HTTPException, OSError, ValueError) as error:
			print(f"[DLNAServer] status page: {error}")
		else:
			result["scan"] = "in progress" in page or "being updated" in page
			for key, text in self.COUNTS.items():
				match = compileRegex(rf"{text}\D*(\d+)").search(page)
				if match:
					result[key] = int(match.group(1))
		return result

	def databaseSize(self, folder):
		"""The size of the database with the covers and the free space, in bytes (in a thread, there can be many covers)."""
		paths = [join(folder, "files.db")]
		for root, _folders, files in walk(join(folder, "art_cache")):
			paths += [join(root, x) for x in files]
		size = free = 0
		for path in paths:
			try:
				size += getsize(path)
			except OSError:  # Deleted in the meantime.
				pass
		try:
			space = statvfs(folder)
			free = space.f_bavail * space.f_frsize
		except OSError:
			pass
		return size, free

	def isWritable(self, folder):
		path = join(folder, ".dlnaserver")
		try:
			with open(path, "wb"):
				pass
			remove(path)
			result = True
		except OSError:
			result = False
		return result


daemon = MiniDlnaDaemon()
