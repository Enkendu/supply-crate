/* ---------- clusters: servers that share a cluster ID and folder, so players can move between maps ---------- */

import { html } from './html.js';
import { $, $$, $must, CLUSTERS_PAGE, state } from './state.js';
import { registerPage, render } from './pages.js';
import { apiGet, apiPath, apiPost, errorMessage } from './api.js';
import { askToConfirm } from './dialog.js';
import { reviewTexts } from './review.js';
import { toast } from './settings-pages.js';
/** @import { Html } from './html.js' */

/**
 * What players may carry between the cluster's servers.
 * @typedef {{ survivors: boolean, items: boolean, dinos: boolean }} Transfers
 */
/**
 * A server as the manager lists it for clusters.
 * @typedef {object} ClusterServer
 * @property {string} id
 * @property {string} cluster  its cluster ('' for none)
 * @property {boolean} mounted  compose.yaml mounts a cluster folder
 * @property {string[]} mods
 * @property {string} map
 * @property {Transfers} transfers
 */
/**
 * A cluster.
 * @typedef {object} Cluster
 * @property {string} id
 * @property {string} folder  relative to the servers folder
 * @property {boolean} exists
 * @property {string[]} members
 */
/**
 * One file a cluster change writes.
 * @typedef {{ server: string, file: string, before: string, after: string }} ClusterFileChange
 */

/** The cluster being made or changed. */
/**
 * @typedef {object} ClusterForm
 * @property {string} id
 * @property {boolean} isNew
 * @property {Set<string>} members
 * @property {Transfers} transfers
 */
const clusterState = {
  /** @type {{ clusters: Cluster[], servers: ClusterServer[] } | null} */ data: null,
  error: '',
  loading: false,
  busy: false,
  /** @type {ClusterForm | null} */ form: null,
};
const TRANSFER_KINDS = /** @type {const} */ ([
  ['survivors', 'Characters'],
  ['items', 'Items'],
  ['dinos', 'Dinos'],
]);

/**
 * The clusters and servers, which the page's handlers only use once they are loaded.
 * @returns {{ clusters: Cluster[], servers: ClusterServer[] }}
 */
function loadedClusters() {
  if (!clusterState.data) throw new Error('The clusters are not loaded.');
  return clusterState.data;
}
/**
 * The cluster being made or changed: the form's handlers only run while it is open.
 * @returns {ClusterForm}
 */
function openForm() {
  if (!clusterState.form) throw new Error('No cluster is being changed.');
  return clusterState.form;
}
/**
 * A server's name for people.
 * @param {string} sid
 * @returns {string}
 */
const serverName = (sid) => state.servers.find((s) => s.id === sid)?.name || sid;
/**
 * Which servers in the list are running now (their changes apply at the next start).
 * @param {string[]} sids
 * @returns {string[]}
 */
const runningServersOf = (sids) =>
  sids.filter((sid) => ['running', 'restarting'].includes(state.servers.find((s) => s.id === sid)?.state ?? ''));

/**
 * @param {{ clusters: Cluster[], servers: ClusterServer[] }} d
 * @returns {Html}
 */
function clusterListHtml(d) {
  if (!d.clusters.length) return html`<div class="help">No clusters yet.</div>`;
  const rows = d.clusters.map((c, i) => {
    const first = d.servers.find((s) => s.id === c.members[0]);
    const carry = first ? TRANSFER_KINDS.filter(([k]) => first.transfers[k]).map(([, l]) => l.toLowerCase()) : [];
    return html`<tr><td class="nm">${c.id}<div class="help">${c.folder}${c.exists ? '' : ' (made at the first change)'}</div></td><td>${c.members.length ? c.members.map(serverName).join(', ') : html`<span class="help">no servers</span>`}<div class="help">${carry.length ? `Players can carry: ${carry.join(', ')}` : 'Nothing can be carried between the maps'}</div></td><td class="a"><button type="button" class="btn small" data-cledit="${i}">Change</button></td></tr>`;
  });
  return html`<table class="bk"><thead><tr><th>Cluster</th><th class="w">Servers</th><th></th></tr></thead><tbody>${rows}</tbody></table>`;
}
/**
 * @param {ClusterForm} f
 * @param {{ clusters: Cluster[], servers: ClusterServer[] }} d
 * @returns {Html}
 */
function clusterFormHtml(f, d) {
  const servers = d.servers.map((s) => {
    const other = s.cluster && s.cluster !== f.id ? html` <span class="help">(now in ${s.cluster})</span>` : '';
    return html`<label><input type="checkbox" data-clmember="${s.id}" ${f.members.has(s.id) ? 'checked' : ''}> ${serverName(s.id)} <span class="help">${s.map}</span>${other}</label>`;
  });
  const kinds = TRANSFER_KINDS.map(
    ([k, l]) => html`<label><input type="checkbox" data-clkind="${k}" ${f.transfers[k] ? 'checked' : ''}> ${l}</label>`,
  );
  return html`<h2>${f.isNew ? 'New cluster' : `Change ${f.id}`}</h2>
  ${f.isNew ? html`<div class="row"><div><div class="lab">Name</div><div class="help">Letters, digits, - and _ (no spaces). It is the cluster ID and the folder name.</div></div><div class="ctl"><input type="text" id="clName" aria-label="Cluster name" maxlength="40" autocomplete="off" spellcheck="false" value="${f.id}" placeholder="e.g. MyCluster"></div><div></div></div>` : ''}
  <div class="row"><div><div class="lab">Servers</div><div class="help">The maps players can move between. A server can be in one cluster.</div></div><div class="ctl stack">${servers}</div><div></div></div>
  <div class="row"><div><div class="lab">Players can carry</div><div class="help">Uploading at an obelisk, terminal or transmitter, and downloading on another map.</div></div><div class="ctl stack">${kinds}</div><div></div></div>
  <div class="toolbar"><button type="button" class="btn primary" id="clShow" ${clusterState.busy ? 'disabled' : ''}>Show the changes</button>${f.isNew ? '' : html`<button type="button" class="btn danger" id="clRemove" ${clusterState.busy ? 'disabled' : ''}>Remove the cluster</button>`}<button type="button" class="btn" id="clCancel">Cancel</button></div>`;
}
/** @returns {Html} */
function clustersPageHtml() {
  let h = html`<h2 class="mt-4">Clusters</h2>\n  <div class="note">Servers in a cluster share a cluster folder, so players can take their character, items and dinos from one map to another.
  The wizard changes three files of each server (server.env, compose.yaml and GameUserSettings.ini); you see every change first and the old files are backed up.
  It never starts or stops a server: changes apply at each server's next start. The cluster folder, which holds what players have uploaded, is never deleted.</div>`;
  if (clusterState.error) return html`${h}<div class="note warn">${clusterState.error}</div>`;
  if (!clusterState.data) return html`${h}<div class="help">Loading…</div>`;
  if (clusterState.form) return html`${h}${clusterFormHtml(clusterState.form, clusterState.data)}`;
  h = html`${h}${clusterListHtml(clusterState.data)}`;
  return html`${h}<div class="toolbar"><button type="button" class="btn" id="clNew">New cluster</button></div>`;
}

/** Fetch the clusters (once; changes update them from their answers). */
async function loadClusters() {
  if (clusterState.loading) return;
  clusterState.loading = true;
  try {
    clusterState.data = await apiGet(apiPath('clusters'));
    clusterState.error = '';
  } catch (err) {
    clusterState.error = "Couldn't load the clusters: " + errorMessage(err);
  }
  clusterState.loading = false;
  if (state.cat === CLUSTERS_PAGE) render();
}
/**
 * Open the form for a new cluster, or for changing cluster C.
 * @param {Cluster} [c]
 */
function openClusterForm(c) {
  const first = c && loadedClusters().servers.find((s) => s.id === c.members[0]);
  clusterState.form = {
    id: c?.id || '',
    isNew: !c,
    members: new Set(c?.members || []),
    transfers: first ? { ...first.transfers } : { survivors: true, items: true, dinos: true },
  };
  render();
}
/**
 * Show the changes for making MEMBERS the cluster, and write them if the user says Save.
 * @param {string[]} members
 */
async function planAndApplyCluster(members) {
  const f = openForm();
  const body = { id: f.id, members, transfers: f.transfers };
  clusterState.busy = true;
  render();
  try {
    const plan = await apiPost(apiPath('clusters', 'plan'), body);
    /** @type {ClusterFileChange[]} */
    const changes = plan.changes;
    if (!changes.length) {
      toast('Nothing to change: the servers are already set up like this.');
      return;
    }
    if (plan.warnings.length && !(await askToConfirm(plan.warnings.join('\n\n') + '\n\nGo on?', { ok: 'Go on' })))
      return;
    const items = changes.map((c) => ({
      name: `${serverName(c.server)}: ${c.file}`,
      before: c.before,
      after: c.after,
    }));
    if (!(await reviewTexts(items))) return;
    const seen = Object.fromEntries(changes.map((c) => [`${c.server}/${c.file}`, c.before]));
    const j = await apiPost(apiPath('clusters', 'apply'), { ...body, seen });
    clusterState.data = { clusters: j.clusters, servers: j.servers };
    clusterState.form = null;
    /** @type {{ server: string }[]} */
    const written = j.written;
    const running = runningServersOf([...new Set(written.map((w) => w.server))]);
    toast(
      'Saved. ' +
        (running.length
          ? `Restart ${running.map(serverName).join(', ')} to apply it; the others pick it up at their next start.`
          : 'It applies at each server’s next start.'),
    );
  } catch (err) {
    toast(errorMessage(err), true);
  } finally {
    clusterState.busy = false;
    render();
  }
}
/** Read the name box and the ticked servers, then show the changes. */
function showClusterChanges() {
  const f = openForm();
  if (f.isNew) f.id = $must('#clName').value.trim();
  if (!f.id) {
    toast('Give the cluster a name first.', true);
    return;
  }
  if (f.isNew && loadedClusters().clusters.some((c) => c.id.toLowerCase() === f.id.toLowerCase())) {
    toast(`There's already a cluster called ${f.id}. Change that one instead.`, true);
    return;
  }
  if (!f.members.size) {
    toast(
      f.isNew ? 'Tick the servers to put in the cluster.' : 'Tick at least one server, or remove the cluster.',
      true,
    );
    return;
  }
  planAndApplyCluster([...f.members]);
}
/** Take every server out of the cluster (after asking); its folder is kept. */
async function removeCluster() {
  const f = openForm();
  if (
    !(await askToConfirm(
      `Take every server out of ${f.id}?\n\nThe cluster folder and what players have uploaded stay where they are.`,
      { ok: 'Show the changes' },
    ))
  )
    return;
  planAndApplyCluster([]);
}
function wireClustersPage() {
  /**
   * @param {string} sel
   * @param {() => unknown} fn
   */
  const on = (sel, fn) => {
    const el = $(sel);
    if (el) el.onclick = fn;
  };
  on('#clNew', () => openClusterForm());
  on('#clShow', showClusterChanges);
  on('#clRemove', removeCluster);
  on('#clCancel', () => {
    clusterState.form = null;
    render();
  });
  const name = $('#clName');
  if (name) name.oninput = () => (openForm().id = name.value.trim());
  for (const b of $$('[data-cledit]'))
    b.onclick = () => openClusterForm(loadedClusters().clusters[Number(b.dataset.cledit)]);
  for (const c of $$('[data-clmember]'))
    c.onchange = () => {
      const sid = c.dataset.clmember ?? '';
      if (c.checked) openForm().members.add(sid);
      else openForm().members.delete(sid);
    };
  for (const c of $$('[data-clkind]'))
    c.onchange = () => (openForm().transfers[/** @type {keyof Transfers} */ (c.dataset.clkind)] = c.checked);
}

/** Register the Clusters page. Called once by startup.js. */
export function initClusters() {
  registerPage({
    name: CLUSTERS_PAGE,
    icon: 'cluster',
    group: 'manager',
    order: 1.5,
    available: () => state.mode === 'api',
    html: clustersPageHtml,
    wire: wireClustersPage,
    load: () => {
      if (!clusterState.data && !clusterState.error) loadClusters();
    },
  });
}
