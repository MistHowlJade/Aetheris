import { createContext, useContext } from 'react';

export type PageId =
  | 'home'
  | 'launch-settings'
  | 'modpacks'
  | 'mods'
  | 'datapacks'
  | 'downloads'
  | 'instances'
  | 'worlds'
  | 'screenshots'
  | 'lan'
  | 'servers'
  | 'accounts'
  | 'game-settings'
  | 'logs'
  | 'performance'
  | 'crash'
  | 'update';

export const NavCtx = createContext<(page: PageId) => void>(() => {});
export const useNav = () => useContext(NavCtx);
