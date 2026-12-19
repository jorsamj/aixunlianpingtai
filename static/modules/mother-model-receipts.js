export function motherModelReceiptKeys(session) {
  const provider = session?.provider;
  const username = session?.user?.username;
  if (!session?.authenticated || !provider || !username) return null;
  const scope = JSON.stringify([provider, username, '__system__', 'mother_models']);
  return {
    scan: 'mother-model-scan-task:' + scope,
    registration: 'mother-model-registration-task:' + scope,
  };
}
