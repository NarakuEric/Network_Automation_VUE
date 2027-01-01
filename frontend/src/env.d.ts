/// <reference types="vite/client" />

declare module '*.vue' {
  import type { DefineComponent } from 'vue';
  const component: DefineComponent<{}, {}, any>;
  export default component;
}

declare global {
  interface NaopUpdateBridge {
    info: () => Promise<Record<string, any>>;
    check: (mode?: string) => Promise<any>;
    onProgress: (cb: (data: any) => void) => () => void;
    onInitial: (cb: (data: any) => void) => (() => void) | undefined;
    initial: () => Promise<any>;
    apply: (info: any, kind: string) => Promise<any>;
    pickLocalInstaller: () => Promise<string | null>;
    installLocal: (file: string) => Promise<any>;
  }

  interface NaopBridge {
    apiBase: string;
    wsBase: string;
    apiToken: string;
    isDesktop: boolean;
    update?: NaopUpdateBridge;
    openExternal?: (url: string) => any;
    onBackendRestart?: (cb: (info: { attempt: number; delay: number }) => void) => () => void;
  }

  interface Window {
    naop?: NaopBridge;
  }

  const __NAOP_BUILD_META__: {
    version: string;
    build: string;
    buildId?: string;
  };
}

export {};

declare module 'vue-router' {
  interface RouteMeta {
    title?: string;
    icon?: string;
    group?: string;
  }
}
