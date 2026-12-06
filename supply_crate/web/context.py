"""What the request handlers share with the running manager: set up once by manager.main().

ROADMAP step D19 replaces these module globals with one App object handed to the handlers.
"""

from .. import discordbot, gamedata, schedules

GAMEDATA = gamedata.Scanner()  # item names + normal recipes read from each server's game files
BOT: discordbot.Runner | None = None  # discordbot.Runner, set in main()
SCHED: schedules.Scheduler | None = None  # schedules.Scheduler, set in main()
