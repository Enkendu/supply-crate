// A fake Supply Crate manager for the browser test: serves the built page and answers the API with made-up data
// (two servers, a little game data), so every page has something to show. Nothing here is a real server. The page
// gets the real manager's Content-Security-Policy (worked out by supply_crate/web/security.py), so a script or style
// the policy would block fails the test here too.
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { createServer } from 'node:http';

const PAGE = new URL('../../ark-settings-editor.html', import.meta.url);
const REPO = new URL('../../', import.meta.url);
/** The fake manager's "now" (seconds since 1970): its times are this or a bit before. */
export const NOW = 1_800_000_000;
const SERVER = 'test-island';
const GIB = 1024 ** 3;
/** An all-server action of the two servers: running (the first one's job running) or finished. */
const ALL_RUN = (action, running) => ({
  action,
  warnMinutes: '5',
  started: NOW,
  running,
  rows: [
    { id: SERVER, name: 'Test Island', result: running ? 'running' : 'done', ok: running ? null : true },
    { id: 'test-center', name: 'Test Center', result: running ? 'waiting' : 'skipped: not running', ok: null },
  ],
});

const GUS = `[ServerSettings]
DifficultyOffset=1.000000
ServerPassword=
ServerAdminPassword=adminpass
MaxTamedDinos=5000
AllowFlyerCarryPvE=True
CustomSettingNotInCatalog=42

[SessionSettings]
SessionName=Test Island

[MessageOfTheDay]
Message=Welcome
`;
const GAME = `[/script/shootergame.shootergamemode]
MaxTamedDinos=5000
bOnlyAllowSpecifiedEngrams=False
PerLevelStatsMultiplier_Player[0]=1.5
ConfigOverrideItemCraftingCosts=(ItemClassString="PrimalItemStructure_StoneWall_C",BaseCraftingResourceRequirements=((ResourceItemTypeString="PrimalItemResource_Stone_C",BaseResourceRequirement=10.0,bCraftingRequireExactResourceType=False)))
ConfigOverrideItemMaxQuantity=(ItemClassString="PrimalItemResource_Stone_C",Quantity=(MaxItemQuantity=200,bIgnoreMultiplier=True))
OverrideNamedEngramEntries=(EngramClassName="EngramEntry_StoneWall_C",EngramLevelRequirement=5,EngramPointsCost=3)
EngramEntryAutoUnlocks=(EngramClassName="EngramEntry_StoneWall_C",LevelToAutoUnlock=10)
ConfigOverrideSupplyCrateItems=(SupplyCrateClassString="SupplyCrate_Level03_C",MinItemSets=1,MaxItemSets=1,NumItemSetsPower=1.0,bSetsRandomWithoutReplacement=True,ItemSets=((MinNumItems=1,MaxNumItems=1,NumItemsPower=1.0,SetWeight=1.0,bItemsRandomWithoutReplacement=True,ItemEntries=((EntryWeight=1.0,ItemClassStrings=("PrimalItemResource_Stone_C"),ItemsWeights=(1.0),MinQuantity=1,MaxQuantity=5,MinQuality=1.0,MaxQuality=1.0,bForceBlueprint=False,ChanceToBeBlueprintOverride=0.0)))))
DinoSpawnWeightMultipliers=(DinoNameTag=Raptor,SpawnWeightMultiplier=2.0,OverrideSpawnLimitPercentage=False)
NPCReplacements=(FromClassName="Dodo_Character_BP_C",ToClassName="Raptor_Character_BP_C")
ConfigAddNPCSpawnEntriesContainer=(NPCSpawnEntriesContainerClassString="DinoSpawnEntries_Beach_C",NPCSpawnEntries=((AnEntryName="Rex",EntryWeight=0.1,NPCsToSpawnStrings=("Rex_Character_BP_C"))))
`;
const ENV = `SESSION_NAME=Test Island
SERVER_PASSWORD=
ADMIN_PASSWORD=adminpass
MAX_PLAYERS=10
GAME_MOD_IDS=111111111,222222222
ARK_EXTRA_OPTS=-ForceAllowCaveFlyers -servergamelog
`;

const crash = { loop: false, runs: 0, crashes: 0, failedLoad: false, lastSave: NOW - 600, since: null, restarts: 0 };
const servers = [
  { id: SERVER, name: 'Test Island', container: 'ark-test-island', state: 'running', status: 'Up 2 hours' },
  { id: 'test-center', name: 'Test Center', container: 'ark-test-center', state: 'exited', status: 'Exited (0)' },
].map((s) => ({ ...s, job: null, canStart: true, canStop: true, saveCooldown: 0, crash }));

const commandLine = {
  args: ['TheIsland?listen?SessionName=Test Island?ServerAdminPassword=***', '-ForceAllowCaveFlyers', '-servergamelog'],
  text: 'TheIsland?listen?SessionName=Test Island?ServerAdminPassword=*** -ForceAllowCaveFlyers -servergamelog',
  parsed: {
    map: 'TheIsland',
    query: [
      ['listen', null],
      ['SessionName', 'Test Island'],
      ['ServerAdminPassword', '***'],
    ],
    opts: ['-ForceAllowCaveFlyers', '-servergamelog'],
  },
};

const recipe = (cls, name, res) => ({ cls, name, dlc: '', folder: 'Items', recipe: res, own: true });
const GAME_DATA = {
  items: [
    recipe('PrimalItemStructure_StoneWall_C', 'Stone Wall', [['PrimalItemResource_Stone_C', 20, false]]),
    recipe('PrimalItemAmmo_ArrowStone_C', 'Stone Arrow', [['PrimalItemResource_Stone_C', 1, false]]),
    {
      ...recipe('PrimalItemStructure_TestStairs_C', 'Test Stairs', [['PrimalItemResource_Stone_C', 30, false]]),
      dlc: 'TestMod',
    },
  ],
  names: {
    PrimalItemResource_Stone_C: 'Stone',
    PrimalItemStructure_StoneWall_C: 'Stone Wall',
    PrimalItemAmmo_ArrowStone_C: 'Stone Arrow',
    PrimalItemStructure_TestStairs_C: 'Test Stairs',
  },
  stacks: [
    { cls: 'PrimalItemResource_Stone_C', name: 'Stone', dlc: '', stack: 100, set: true },
    { cls: 'PrimalItemAmmo_ArrowStone_C', name: 'Stone Arrow', dlc: '', stack: 100, set: true },
  ],
  engrams: [
    {
      cls: 'EngramEntry_StoneWall_C',
      name: 'Stone Wall',
      item: 'PrimalItemStructure_StoneWall_C',
      dlc: '',
      level: 16,
      points: 6,
      manual: true,
    },
  ],
  crates: [
    {
      cls: 'SupplyCrate_Level03_C',
      dlc: '',
      folder: 'Crates',
      level: 3,
      minSets: 1,
      maxSets: 1,
      setsPower: 1,
      noRepeat: true,
      minQ: 1,
      maxQ: 1,
      water: false,
      sets: [
        {
          name: 'Basics',
          min: 1,
          max: 1,
          power: 1,
          weight: 1,
          noRepeat: true,
          entries: [
            {
              name: 'Stone',
              weight: 1,
              items: ['PrimalItemResource_Stone_C'],
              weights: [],
              minQty: 1,
              maxQty: 5,
              minQ: 1,
              maxQ: 1,
              bp: false,
              bpChance: 0,
            },
          ],
          file: 'LootItemSet_Basics_C',
        },
      ],
    },
  ],
  dinos: [
    { cls: 'Dodo_Character_BP_C', name: 'Dodo', tag: 'Dodo', dlc: '' },
    { cls: 'Raptor_Character_BP_C', name: 'Raptor', tag: 'Raptor', dlc: '' },
    { cls: 'Rex_Character_BP_C', name: 'Rex', tag: 'Rex', dlc: '' },
  ],
  spawns: [
    {
      cls: 'DinoSpawnEntries_Beach_C',
      dlc: '',
      entries: [
        { name: 'Dodos', weight: 3, dinos: ['Dodo_Character_BP_C'], chances: [1] },
        { name: 'Raptors', weight: 1, dinos: ['Raptor_Character_BP_C', 'Raptor_Character_BP_C'], chances: [1, 1] },
      ],
      limits: [{ dino: 'Raptor_Character_BP_C', max: 0.2 }],
    },
  ],
  scanned: NOW - 3600,
  errors: 0,
  files: 13,
  mods: [
    { id: '111111', name: 'TestMod', found: true },
    { id: '222222', name: 'Mod 222222', found: false },
  ],
  scanning: false,
};

const scheduleOf = (s) => ({
  id: s.id,
  name: s.name,
  state: s.state,
  settings: {
    restart: { on: s.id === SERVER, time: '05:00', days: [0, 1, 2, 3, 4, 5, 6] },
    updates: { on: false, every: 60 },
    warn: 15,
    players: 'countdown',
    crashGuard: true,
    messages: { on: s.id === SERVER, every: 30, lines: s.id === SERVER ? ['Made-up message'] : [] },
    cleanup: { on: false, keep: 3 },
    presetPlans:
      s.id === SERVER
        ? [
            {
              id: '0a1b2c3d',
              preset: 'Relaxed',
              repeat: 'weekly',
              start: { day: 4, date: '', time: '18:00' },
              end: { day: 0, date: '', time: '06:00' },
              apply: 'next',
            },
          ]
        : [],
  },
  presetSwitches: s.id === SERVER ? [{ at: NOW + 7200, atText: 'Fri 18:00', to: 'Relaxed', from: '' }] : [],
  next: s.id === SERVER ? NOW + 3600 : null,
  nextText: s.id === SERVER ? 'Tomorrow 05:00' : '',
  lastCheck: NOW - 600,
  check: {
    at: NOW - 600,
    game: false,
    gameText: 'Game is up to date',
    mods: [],
    error: null,
    updateOnStart: true,
    atText: '10 minutes ago',
  },
  checking: false,
  pending: null,
  active: null,
  awaitUp: null,
  crashStop: null,
  job: null,
  updateOnStart: true,
});

const world = (id, kind, group, label, map) => ({
  id,
  kind,
  group,
  label,
  map,
  time: NOW - 7200,
  size: 50_000_000,
  format: 'classic',
  version: 9,
  players: 2,
  tribes: 1,
  full: true,
  mods: [],
});

const PRESET = {
  name: 'Relaxed',
  saved: NOW - 3600,
  source: 'Test Center',
  settings: [
    { file: 'G', section: 'ServerSettings', key: 'DifficultyOffset', values: ['1.0'] },
    { file: 'G', section: 'ServerSettings', key: 'MaxTamedDinos', values: ['8000'] },
    { file: 'G', section: 'ServerSettings', key: 'XPMultiplier', values: ['2'] },
  ],
};
const PRESETS = () => ({
  presets: [PRESET],
  excluded: { keys: ['SessionName', 'ServerAdminPassword', 'Port'], sections: ['SessionSettings'] },
});

/**
 * One mod row of the Mods page (made-up mod).
 * @param {string} id
 * @param {number} position
 * @param {string} status
 */
const mod = (id, position, status) => ({
  id,
  position,
  url: `https://steamcommunity.com/sharedfiles/filedetails/?id=${id}`,
  title: `Made-up mod ${position}`,
  preview: null,
  size: 1_000_000,
  updated: NOW - 86400,
  installed: true,
  installedVersion: NOW - (status === 'update' ? 172800 : 86400),
  status,
  statusText: status === 'update' ? 'An update is waiting' : 'Up to date',
});

const ALL_TRANSFERS = { survivors: true, items: true, dinos: true };
const clusterServer = (id, map, cluster) => ({
  id,
  cluster,
  mounted: !!cluster,
  mods: [],
  map,
  transfers: ALL_TRANSFERS,
});
const CLUSTERS = (members) => ({
  clusters: members.length ? [{ id: 'MadeUp', folder: 'clusters/MadeUp', exists: true, members }] : [],
  servers: [
    clusterServer(SERVER, 'TheIsland', members.includes(SERVER) ? 'MadeUp' : ''),
    clusterServer('test-center', 'TheCenter', members.includes('test-center') ? 'MadeUp' : ''),
  ],
});

/** The answers to GET requests, by path (without the api/ prefix and the query string). */
const GET = {
  clusters: () => CLUSTERS([]),
  [`servers/${SERVER}/mods`]: () => ({
    mods: [mod('111111111', 1, 'ok'), mod('222222222', 2, 'update')],
    extra: [],
    error: null,
    updates: 1,
    problems: 0,
  }),
  presets: PRESETS,
  'console-buttons': () => ({ buttons: [{ label: 'Noon', command: 'SetTimeOfDay 12:00' }] }),
  servers: () => ({ servers, docker: true, lowDisk: null }),
  'all-servers': () => ({ run: null }),
  resources: () => ({
    disk: { free: 412 * GIB, total: 1000 * GIB },
    diskGb: 20,
    memory: { free: 30 * GIB, total: 64 * GIB },
    servers: [{ id: SERVER, name: 'Test Island', memory: 9.5 * GIB }],
    docker: true,
  }),
  [`servers/${SERVER}/files`]: () => ({
    files: { G: GUS, M: GAME, env: ENV },
    names: { G: 'GameUserSettings.ini', M: 'Game.ini', env: 'server.env' },
    warnings: [],
  }),
  [`servers/test-center/files`]: () => ({
    files: { G: '[ServerSettings]\n', M: '[/script/shootergame.shootergamemode]\n', env: 'SESSION_NAME=Test Center\n' },
    names: { G: 'GameUserSettings.ini', M: 'Game.ini', env: 'server.env' },
    warnings: [],
  }),
  [`servers/${SERVER}/launch`]: () => ({
    world: { file: 'TheIsland.ark', exists: true, time: NOW - 600, size: 50_000_000, version: 9, format: 'classic' },
    state: 'running',
    container: 'ark-test-island',
    next: commandLine,
    running: commandLine,
    logged: null,
    pending: [],
    checks: [{ level: 'ok', id: 'classic-ok', text: 'The world is in the classic save format.' }],
    flags: { '-forceallowcaveflyers': 'Allow flyers in caves', '-servergamelog': 'Write a server game log' },
  }),
  [`servers/${SERVER}/player-history`]: () => ({
    players: [
      { id: '0002000000000001', name: 'Made-up Rex', first: NOW - 86400 * 3, last: NOW, playtime: 11100, online: true },
      {
        id: '0002000000000002',
        name: 'Made-up Dodo',
        first: NOW - 86400 * 9,
        last: NOW - 86400 * 2,
        playtime: 540,
        online: false,
      },
    ],
    events: [
      { t: NOW - 3600, kind: 'join', id: '0002000000000001', name: 'Made-up Rex' },
      { t: NOW - 86400 * 2, kind: 'leave', id: '0002000000000002', name: 'Made-up Dodo' },
    ],
    peaks: [
      [NOW - (NOW % 3600), 1],
      [NOW - (NOW % 3600) - 86400 * 2, 2],
      [NOW - (NOW % 3600) - 86400 * 20, 9],
    ],
  }),
  [`servers/${SERVER}/player-lists`]: () => ({
    whitelist: {
      ids: ['0002000000000000'],
      path: 'data/server/ShooterGame/Binaries/Linux/PlayersJoinNoCheckList.txt',
      exists: true,
    },
    admins: { ids: [], path: 'data/server/ShooterGame/Saved/AllowedCheaterSteamIDs.txt', exists: false },
    bans: { ids: [], path: 'data/server/ShooterGame/Binaries/Linux/BanList.txt', exists: false },
  }),
  [`servers/${SERVER}/players`]: () => ({
    online: true,
    players: [{ n: 1, name: 'Player One', id: '0002000000000000' }],
    message: '1 player online',
    checked: NOW,
  }),
  [`servers/${SERVER}/backups`]: () => ({
    current: { map: 'TheIsland', file: 'TheIsland.ark', exists: true, warnings: [], time: NOW - 600, size: 50_000_000 },
    items: [
      {
        id: 'backup-1',
        kind: 'backup',
        scope: 'full',
        name: 'Daily backup',
        time: NOW - 86400,
        size: 40_000_000,
        restorable: true,
        note: 'before an update',
      },
      {
        id: 'settings-1',
        kind: 'settings',
        scope: 'settings',
        name: 'Settings saved',
        time: NOW - 3600,
        size: 20_000,
        restorable: true,
        note: '',
      },
    ],
    state: 'running',
    job: null,
  }),
  [`servers/${SERVER}/gamedata`]: () => GAME_DATA,
  [`servers/test-center/gamedata`]: () => GAME_DATA,
  [`jobs/${SERVER}`]: () => ({ job: null }),
  discord: () => ({
    enabled: true,
    hasToken: true,
    tokenEnd: 'abcd',
    access: 'discord',
    allowedUsers: [],
    allowedRoles: [],
    channelId: '100000000000000001',
    appId: '100000000000000002',
    invite: 'https://discord.com/oauth2/authorize?client_id=100000000000000002',
    configFile: 'discord.json',
    status: {
      state: 'connected',
      message: 'Connected',
      user: 'Test bot',
      since: NOW - 3600,
      guilds: [{ id: '100000000000000003', name: 'Test guild' }],
      appId: '100000000000000002',
      invite: 'https://discord.com/oauth2/authorize?client_id=100000000000000002',
      events: ['Connected to Discord'],
    },
  }),
  schedules: () => ({
    now: NOW,
    tz: 'UTC',
    nowText: '12:00',
    alerts: {
      channelId: '',
      crashes: true,
      restarts: true,
      updates: true,
      starts: true,
      stops: true,
      manualRestarts: true,
      lowDisk: false,
      presets: false,
      players: false,
      diskGb: 20,
    },
    discord: { hasToken: true, commandChannel: '100000000000000001', alertChannel: '100000000000000001' },
    servers: servers.map(scheduleOf),
    events: [
      {
        t: NOW - 300,
        sid: SERVER,
        name: 'Test Island',
        kind: 'crash',
        text: 'Test Island crashed and restarted itself.',
        when: '5 min ago',
        log: ['[2026.01.01-10.00.00:000][  0]Saving world...', 'Fatal error: made-up crash'],
      },
      { t: NOW - 600, sid: SERVER, name: 'Test Island', kind: 'stop', text: 'Stopped by hand', when: '10 min ago' },
    ],
  }),
  'new-server': () => ({
    maps: [
      { id: 'TheIsland', name: 'The Island' },
      { id: 'TheCenter', name: 'The Center' },
    ],
    servers: servers.map((s) => ({ id: s.id, name: s.name, map: 'TheIsland', mods: '' })),
    ports: { game: 7800, raw: 7801, query: 27100, rcon: 27101 },
    adminPassword: 'generatedpass123',
    preflight: { ok: true, checks: [{ level: 'ok', text: 'Docker is running' }], diskFreeGB: 500, ramFreeGB: 32 },
    root: '/servers',
  }),
  steamkey: () => ({ hasKey: false, keyEnd: '', file: 'steam.json' }),
  workshop: () => ({
    items: {
      111111111: { found: true, title: 'Test Mod One', app: 346110 },
      222222222: { found: true, title: 'Test Mod Two', app: 346110 },
    },
    error: null,
  }),
  worlds: () => ({
    sources: [
      world('server:test-center', 'server', 'Your servers', 'Test Center: current world', 'TheCenter'),
      world('backup:test-island:backup-1', 'backup', 'Backups of Test Island', 'Daily backup', 'TheIsland'),
    ],
  }),
};

/** The answers to POST and PUT requests (the bodies are logged in `bodies`, not read). */
const POST = {
  presets: () => ({ preset: { ...PRESET, name: 'Saved' }, ...PRESETS() }),
  'console-buttons': () => ({ buttons: [] }),
  [`servers/${SERVER}/motd`]: () => ({ motd: 'Welcome' }),
  'presets/delete': () => ({ ...PRESETS(), presets: [] }),
  [`servers/${SERVER}/active-preset`]: () => ({
    ...PRESETS(),
    active: { [SERVER]: { preset: 'Relaxed', switched: NOW, previous: [] } },
  }),
  [`servers/${SERVER}/active-preset/clear`]: () => ({ ...PRESETS(), active: {} }),
  'all-servers/save': () => ({ run: ALL_RUN('save', true) }),
  'clusters/plan': () => ({
    changes: [
      {
        server: SERVER,
        file: 'server.env',
        before: 'SESSION_NAME=Test Island\n',
        after: 'SESSION_NAME=Test Island\nCLUSTER_ID=MadeUp\n',
      },
      {
        server: 'test-center',
        file: 'compose.yaml',
        before: '    volumes:\n      - ./data:/app\n',
        after: '    volumes:\n      - ./data:/app\n      - ../clusters/MadeUp:/cluster\n',
      },
    ],
    warnings: [],
  }),
  'clusters/apply': () => ({
    written: [
      { server: SERVER, file: 'server.env' },
      { server: 'test-center', file: 'compose.yaml' },
    ],
    ...CLUSTERS([SERVER, 'test-center']),
  }),
  [`servers/${SERVER}/files`]: () => ({
    saved: ['GameUserSettings.ini'],
    backup: 'config-backups/2027-01-15-08-00-00',
  }),
  'new-server': () => ({
    problems: ['Give the server a name.'],
    plan: { name: '', folder: 'new-server', container: 'ark-new-server' },
  }),
};

/** The manager's Content-Security-Policy for the built page. */
function pagePolicy() {
  const code =
    'from supply_crate.web.security import page_policy; ' +
    "print(page_policy(open('ark-settings-editor.html', 'rb').read()), end='')";
  return execFileSync(process.env.PYTHON || 'python3', ['-c', code], { cwd: REPO, encoding: 'utf8' });
}

function send(res, status, body, type = 'application/json', headers = {}) {
  res.writeHead(status, { 'Content-Type': type, 'Cache-Control': 'no-store', ...headers });
  res.end(type === 'application/json' ? JSON.stringify(body) : body);
}

/** The whole body of request REQ, as text. */
function readBody(req) {
  return new Promise((resolve) => {
    let body = '';
    req.on('data', (chunk) => (body += chunk));
    req.on('end', () => resolve(body));
  });
}

/**
 * Start the fake manager on a free port. With api false, it only serves the page (as if opened without a manager).
 * ANSWERS adds or replaces answers: "METHOD path" (path without api/) -> function(body, query) returning the JSON
 * answer, or { status, body } for another status than 200. Returns { url, requests, bodies, missing, close() };
 * requests lists every request as "METHOD path", bodies the ["METHOD path", body] of every POST and PUT, missing
 * the API requests the fake has no answer for (a 404, which Chrome logs as a console error but Firefox doesn't).
 */
export async function startFakeManager({ api = true, answers = {} } = {}) {
  const requests = [],
    bodies = [],
    missing = [],
    policy = pagePolicy();
  const server = createServer(async (req, res) => {
    const url = new URL(req.url, 'http://localhost');
    requests.push(`${req.method} ${url.pathname}`);
    const body = req.method === 'GET' ? '' : await readBody(req);
    if (req.method !== 'GET') bodies.push([`${req.method} ${url.pathname}`, body]);
    const own = api && answers[`${req.method} ${url.pathname.slice('/api/'.length)}`];
    if (own) {
      const a = own(body ? JSON.parse(body) : null, url.searchParams);
      return a && a.status ? send(res, a.status, a.body) : send(res, 200, a);
    }
    if (url.pathname === '/')
      return send(res, 200, readFileSync(PAGE, 'utf8'), 'text/html; charset=utf-8', {
        'Content-Security-Policy': policy,
      });
    if (url.pathname === '/favicon.ico') return send(res, 204, '', 'image/x-icon'); // asked for by Chrome
    if (!api || !url.pathname.startsWith('/api/')) return send(res, 404, { error: 'not found' });
    const path = url.pathname.slice('/api/'.length);
    if (path === `servers/${SERVER}/logs`) {
      res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-store' });
      res.write(`data: ${JSON.stringify([{ k: 'server', t: 'Server started' }])}\n\n`);
      return; // left open, like the real log stream
    }
    const answer = req.method === 'GET' ? GET[path] : POST[path];
    if (answer) return send(res, 200, answer());
    missing.push(`${req.method} ${path}`);
    send(res, 404, { error: `no fake answer for ${req.method} ${path}` });
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  return {
    url: `http://127.0.0.1:${server.address().port}/`,
    requests,
    bodies,
    missing,
    close: () => {
      server.closeAllConnections();
      return new Promise((resolve) => server.close(resolve));
    },
  };
}

export const FIXTURE_FILES = { GUS, GAME, ENV };
export { servers as FAKE_SERVERS, ALL_RUN };
