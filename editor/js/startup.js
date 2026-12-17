/* ---------- the page's entry module: the only one that runs anything when it loads. The other modules only
   declare things, so the order they load in doesn't matter. This one registers the pages (in menu order),
   wires the header and starts ---------- */

import './constants.js';
import './html.js';
import './ini-files.js';
import { $must, BACKUPS_PAGE, LAUNCH_PAGE, PLAYERS_PAGE } from './state.js';
import './components.js';
import { render } from './pages.js';
import './api.js';
import './game-data.js';
import { initBackups } from './backups.js';
import { initCraftingCosts } from './crafting-costs.js';
import './dialog.js';
import { initDinoSpawns } from './dino-spawns.js';
import { initDiscord } from './discord.js';
import { initEngrams } from './engrams.js';
import { initLaunchLine } from './launch-line.js';
import { initLocalFiles } from './local-files.js';
import { initLootCrates } from './loot-crates.js';
import { initMods } from './mods.js';
import { initNewServer } from './new-server.js';
import { initPlayers, togglePage } from './players.js';
import { initRemoveServer } from './remove-server.js';
import { initPresets } from './presets.js';
import { initClusters } from './clusters.js';
import { initSchedules } from './schedules.js';
import { confirmForceStop, initServerMode, runServerAction } from './server-api.js';
import { initServerLog } from './server-log.js';
import { changedFiles, initSettingsPages } from './settings-pages.js';
import { initStackSizes } from './stack-sizes.js';
import './worlds.js';
import { initIcons } from './icons.js';
import { initPhoneBar } from './phone-bar.js';

initIcons();
initSettingsPages();
initLocalFiles();
initPlayers();
initBackups();
initRemoveServer();
initMods();
initLaunchLine();
initPresets();
initNewServer();
initClusters();
initDiscord();
initSchedules();
initCraftingCosts();
initStackSizes();
initEngrams();
initLootCrates();
initDinoSpawns();
initServerLog();
initPhoneBar();
$must('#btnPlayers').onclick = () => togglePage(PLAYERS_PAGE);
$must('#btnBackups').onclick = () => togglePage(BACKUPS_PAGE);
$must('#btnLaunch').onclick = () => togglePage(LAUNCH_PAGE);
$must('#btnSaveWorld').onclick = (e) => {
  /** @type {HTMLButtonElement} */ (e.currentTarget).disabled = true;
  runServerAction('save');
};
$must('#btnStart').onclick = () => runServerAction('start');
$must('#btnStop').onclick = () => runServerAction('stop');
$must('#btnRestart').onclick = () => runServerAction('restart');
$must('#btnForce').onclick = () => confirmForceStop();

window.addEventListener('beforeunload', (e) => {
  if (changedFiles().length) {
    e.preventDefault();
    e.returnValue = '';
  }
});
document.addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === 's') {
    e.preventDefault();
    $must('#save').click();
  }
});
initServerMode().then((ok) => {
  if (!ok) render();
});
