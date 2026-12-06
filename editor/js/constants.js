/* ---------- fixed values: the settings catalog (filled in by build.py), INI sections, ARK names ---------- */

/**
 * One setting of the catalog (editor/catalog.txt).
 * @typedef {object} Setting
 * @property {string} k  the INI key
 * @property {string} f  where it is kept: 'G' (GameUserSettings.ini, ServerSettings), 'M' (Game.ini), 'GM' (both),
 *   or 'G:<section>' (another section of GameUserSettings.ini)
 * @property {string} c  the settings page (category) it is shown on
 * @property {string} l  its label
 * @property {string} t  its type: 'b' true/false, 'i' whole number, 'n' number, 's' text, 'p' password
 * @property {string} d  the game's default ('' when there is none)
 * @property {string} [mn]  the slider's lowest value ('' when there is no slider)
 * @property {string} [mx]  the slider's highest value
 * @property {string} [st]  the slider's step
 * @property {string} [h]  help text shown under it
 */
/** @type {Setting[]} every setting the settings pages show, in order */
export const CATALOG = /*CATALOG*/ [];
export const GUS_SECTION = 'ServerSettings';
export const GAME_SECTION = '/script/shootergame.shootergamemode';
/** @type {string[]} the stats, in the order of ARK's stat lists */
export const STAT_NAMES = [
  'Health',
  'Stamina',
  'Torpidity',
  'Oxygen',
  'Food',
  'Water',
  'Temperature',
  'Weight',
  'Melee damage',
  'Movement speed',
  'Fortitude',
  'Crafting speed',
];
/** @type {[string, string][]} the stat lists in Game.ini: [key, label] */
export const STAT_ROWS = [
  ['PerLevelStatsMultiplier_Player', 'Player: per level'],
  ['PlayerBaseStatMultipliers', 'Player: base stats'],
  ['PerLevelStatsMultiplier_DinoWild', 'Wild dino: per level'],
  ['PerLevelStatsMultiplier_DinoTamed', 'Tamed dino: per level'],
  ['PerLevelStatsMultiplier_DinoTamed_Add', 'Tamed dino: taming bonus (add)'],
  ['PerLevelStatsMultiplier_DinoTamed_Affinity', 'Tamed dino: taming bonus (affinity)'],
];
/** @type {Record<string, string>} Game.ini keys that are lists, with their labels */
export const LIST_FAMILIES = {
  ConfigOverrideItemCraftingCosts: 'Crafting cost overrides',
  ConfigOverrideSupplyCrateItems: 'Supply crate / loot overrides',
  ConfigOverrideItemMaxQuantity: 'Stack size overrides',
  OverrideNamedEngramEntries: 'Engram overrides (by name)',
  OverrideEngramEntries: 'Engram overrides (by index)',
  EngramEntryAutoUnlocks: 'Engram auto-unlocks',
  OverridePlayerLevelEngramPoints: 'Engram points per level',
  LevelExperienceRampOverrides: 'Level XP ramps',
  DinoSpawnWeightMultipliers: 'Dino spawn weights',
  NPCReplacements: 'Dino replacements',
  ConfigAddNPCSpawnEntriesContainer: 'Add dino spawns',
  ConfigSubtractNPCSpawnEntriesContainer: 'Remove dino spawns',
  ConfigOverrideNPCSpawnEntriesContainer: 'Override dino spawns',
  HarvestResourceItemAmountClassMultipliers: 'Per-resource harvest amounts',
  DinoClassDamageMultipliers: 'Per-dino damage (wild)',
  TamedDinoClassDamageMultipliers: 'Per-dino damage (tamed)',
  DinoClassResistanceMultipliers: 'Per-dino resistance (wild)',
  TamedDinoClassResistanceMultipliers: 'Per-dino resistance (tamed)',
  PreventDinoTameClassNames: 'Untameable dinos',
  ExcludeItemIndices: 'Excluded supply items',
};
/** @type {string[]} GameUserSettings.ini sections the game client writes (not server settings) */
export const CLIENT_SECTIONS = ['/script/shootergame.shootergameusersettings', 'scalabilitygroups'];
/** @type {[string, string, string][]} server.env fields shown on Administration: [key, label, type] */
export const ENV_FIELDS = [
  ['SESSION_NAME', 'Server name (shown in server list)', 's'],
  ['SERVER_PASSWORD', 'Join password', 'p'],
  ['ADMIN_PASSWORD', 'Admin / RCON password', 'p'],
  ['MAX_PLAYERS', 'Max players', 'i'],
  ['GAME_MOD_IDS', 'Mods (Steam Workshop IDs, in load order)', 'mods'],
];
/** @type {([string, string] | [string, string, string])[]} launch switches: [switch, label, help] */
export const LAUNCH_FLAGS = [
  ['-ForceAllowCaveFlyers', 'Allow flyers in caves'],
  ['-EnableIdlePlayerKick', 'Kick idle players', 'Uses “Kick idle players after” below'],
  ['-ForceRespawnDinos', 'Wild dino wipe at every start', 'Respawns all wild dinos each time the server starts'],
  ['-crossplay', 'Crossplay with Epic Games players'],
  ['-exclusivejoin', 'Whitelist only', 'Only players on the server’s allowed list can join'],
  ['-AutoDestroyStructures', 'Auto-destroy abandoned structures', 'Uses “Auto-destroy old structures” in Structures'],
  ['-NoTransferFromFiltering', 'Allow transfers from any server', 'Cluster setups only'],
  [
    '-PreventHibernation',
    'Keep the whole map active',
    'Dinos and crops update even with no players nearby. Uses more CPU and RAM',
  ],
  ['-servergamelog', 'Write a server game log'],
  ['-servergamelogincludetribelogs', 'Include tribe logs in the game log'],
  ['-UseDynamicConfig', 'Use official dynamic config', 'Lets Wildcard’s live event settings apply'],
  ['-usecache', 'Faster startup (use cache)'],
];
/** @type {[string, string][]} the events a server can run: [name, label] */
export const ACTIVE_EVENTS = [
  ['', 'None'],
  ['WinterWonderland', 'Winter Wonderland'],
  ['Easter', 'Eggcellent Adventure (Easter)'],
  ['FearEvolved', 'Fear Evolved (Halloween)'],
  ['TurkeyTrial', 'Turkey Trial (Thanksgiving)'],
  ['vday', 'Love Evolved (Valentine’s)'],
  ['Summer', 'Summer Bash'],
  ['birthday', 'ARK Anniversary'],
  ['Arkaeology', 'ARKaeology'],
  ['ExtinctionChronicles', 'Extinction Chronicles'],
  ['PAX', 'PAX'],
];
/** @type {Record<string, string>} INI keys (lower case) that server.env overrides, with the server.env key */
export const ENV_OVERRIDES = {
  sessionname: 'SESSION_NAME',
  serverpassword: 'SERVER_PASSWORD',
  serveradminpassword: 'ADMIN_PASSWORD',
  maxplayers: 'MAX_PLAYERS',
  activemods: 'GAME_MOD_IDS',
};
