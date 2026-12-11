export function motherModelReceiptKeys(session: {
  authenticated: boolean;
  provider?: string;
  user?: { username: string };
}): { scan: string; registration: string } | null;
