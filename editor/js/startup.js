$('#btnPlayers').onclick = () => togglePage(PLAYERS_PAGE);
$('#btnBackups').onclick = () => togglePage(BACKUPS_PAGE);
$('#btnLaunch').onclick = () => togglePage(LAUNCH_PAGE);
$('#btnSaveWorld').onclick = (e) => {
  e.currentTarget.disabled = true;
  runServerAction('save');
};
$('#btnStart').onclick = () => runServerAction('start');
$('#btnStop').onclick = () => runServerAction('stop');
$('#btnRestart').onclick = () => runServerAction('restart');
$('#btnForce').onclick = () => confirmForceStop();

window.addEventListener('beforeunload', (e) => {
  if (changedFiles().length) {
    e.preventDefault();
    e.returnValue = '';
  }
});
document.addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === 's') {
    e.preventDefault();
    $('#save').click();
  }
});
initServerMode().then((ok) => {
  if (!ok) render();
});
