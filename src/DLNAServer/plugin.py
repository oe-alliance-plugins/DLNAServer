# Loaded at the start of enigma2: only the settings. ui.py is loaded when the plugin is opened.
from Components.config import ConfigSubsection, ConfigYesNo, config
from Plugins.Plugin import PluginDescriptor

from . import _

config.plugins.dlnaserver = ConfigSubsection()
config.plugins.dlnaserver.autostart = ConfigYesNo(default=False)  # Only of version 1.0, see autostart().


def main(session, **kwargs):
	from .ui import DLNAServerSetup
	session.open(DLNAServerSetup)


def autostart(reason, **kwargs):
	"""Version 1.0 started MiniDLNA here. Now the init system does it, as in the network settings of the image."""
	if reason == 0 and config.plugins.dlnaserver.autostart.value:
		from .minidlna import daemon
		if daemon.isInstalled():
			config.plugins.dlnaserver.autostart.value = False
			config.plugins.dlnaserver.autostart.save()
			commands = [] if daemon.getAutostart() else [daemon.autostartCommand(True)]
			if not daemon.isRunning():
				commands.append((daemon.SCRIPT, "start"))
			daemon.run(commands)


def Plugins(**kwargs):
	return [
		PluginDescriptor(name=_("DLNA Server"), description=_("Share movies, music and pictures in the network"), where=PluginDescriptor.WHERE_PLUGINMENU, icon="plugin.png", fnc=main),
		PluginDescriptor(where=PluginDescriptor.WHERE_AUTOSTART, fnc=autostart)
	]
