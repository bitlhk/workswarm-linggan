import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from 'react';
import { breakpoints, canFitBoth, canFitToolPanelOnly, type BreakpointKey } from '../styles/breakpoints';

/* ── 基础：通用媒体查询 ── */

export function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(() => {
    if (typeof window === 'undefined') return false;
    return window.matchMedia(query).matches;
  });

  useEffect(() => {
    const mql = window.matchMedia(query);
    const handler = (e: MediaQueryListEvent) => setMatches(e.matches);
    setMatches(mql.matches);
    mql.addEventListener('change', handler);
    return () => mql.removeEventListener('change', handler);
  }, [query]);

  return matches;
}

export function useMaxWidth(key: BreakpointKey): boolean {
  return useMediaQuery(`(max-width: ${breakpoints[key]}px)`);
}

export function useMinWidth(key: BreakpointKey): boolean {
  return useMediaQuery(`(min-width: ${breakpoints[key]}px)`);
}

/* ── 业务：侧边栏 / 工具面板布局状态 ── */

export function useResponsiveLayout() {
  const isMobile = useMaxWidth('sm');
  // ≤1280px 时收起态工具浮层（tool-panel-collapsed）默认不自动打开：
  // 页面加载与窗口变窄跨过断点时隐藏，用户仍可手动展开
  const isToolPanelAutoHideViewport = useMaxWidth('toolPanelAutoHide');
  const [toolPanelHidden, setToolPanelHidden] = useState(false);

  useEffect(() => {
    if (isToolPanelAutoHideViewport) {
      setToolPanelHidden(true);
    }
  }, [isToolPanelAutoHideViewport]);

  return {
    isMobile,
    isToolPanelAutoHideViewport,
    toolPanelHidden,
    setToolPanelHidden,
  };
}

/* ── 业务：面板互斥 / 全屏判定 ── */

export interface ResponsivePanelResizeParams {
  isTeamAreaExpanded: boolean;
  conversationSidebarCollapsed: boolean;
  setSingleAgentPanelExpanded: (expanded: boolean) => void;
  setTeamAreaExpanded: (expanded: boolean) => void;
  mode: string;
}

export function useResponsivePanelResize({
  isTeamAreaExpanded,
  conversationSidebarCollapsed,
  setSingleAgentPanelExpanded,
  setTeamAreaExpanded,
  mode,
}: ResponsivePanelResizeParams) {
  const [shouldFullscreen, setShouldFullscreen] = useState(false);
  const [sidebarAutoCollapsed, setSidebarAutoCollapsed] = useState(false);
  const stateRef = useRef({ isTeamAreaExpanded, conversationSidebarCollapsed, mode });
  stateRef.current = { isTeamAreaExpanded, conversationSidebarCollapsed, mode };
  const prevRef = useRef({ isTeamAreaExpanded, conversationSidebarCollapsed });

  useLayoutEffect(() => {
    if (!isTeamAreaExpanded) {
      setShouldFullscreen(false);
      setSidebarAutoCollapsed(false);
      prevRef.current = { isTeamAreaExpanded, conversationSidebarCollapsed };
      return;
    }

    const prev = prevRef.current;
    const justExpanded = isTeamAreaExpanded && !prev.isTeamAreaExpanded;
    prevRef.current = { isTeamAreaExpanded, conversationSidebarCollapsed };

    const check = (isUserAction: boolean) => {
      const s = stateRef.current;
      setSidebarAutoCollapsed(!canFitBoth());
      if (!canFitToolPanelOnly()) {
        if (isUserAction) {
          setShouldFullscreen(true);
        } else if (s.isTeamAreaExpanded && !shouldFullscreen) {
          if (s.mode === 'team') {
            setTeamAreaExpanded(false);
          } else {
            setSingleAgentPanelExpanded(false);
          }
        }
        return;
      }
      setShouldFullscreen(false);
    };

    check(justExpanded);
    const onResize = () => check(false);
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, [isTeamAreaExpanded, shouldFullscreen, setSingleAgentPanelExpanded, setTeamAreaExpanded]);

  useEffect(() => {
    if (shouldFullscreen) {
      prevRef.current = { isTeamAreaExpanded, conversationSidebarCollapsed };
      return;
    }
    if (canFitBoth()) {
      prevRef.current = { isTeamAreaExpanded, conversationSidebarCollapsed };
      return;
    }

    const prev = prevRef.current;
    const sidebarJustExpanded = !conversationSidebarCollapsed && prev.conversationSidebarCollapsed;

    if (sidebarJustExpanded && isTeamAreaExpanded) {
      if (mode === 'team') {
        setTeamAreaExpanded(false);
      } else {
        setSingleAgentPanelExpanded(false);
      }
    }

    prevRef.current = { isTeamAreaExpanded, conversationSidebarCollapsed };
  }, [shouldFullscreen, isTeamAreaExpanded, conversationSidebarCollapsed, mode, setSingleAgentPanelExpanded, setTeamAreaExpanded]);

  return { shouldFullscreen, sidebarAutoCollapsed };
}

/* ── 业务：Welcome 气泡定位 ── */

export interface WelcomeBubblePositionParams {
  scrollRef: RefObject<HTMLDivElement>;
  bubbleRef: RefObject<HTMLDivElement>;
  active: boolean;
}

export function useWelcomeBubblePosition({ scrollRef, bubbleRef, active }: WelcomeBubblePositionParams) {
  useLayoutEffect(() => {
    if (!active) return;
    const scroll = scrollRef.current;
    const bubble = bubbleRef.current;
    const composer = bubble?.parentElement;
    if (!scroll || !bubble || !composer || typeof ResizeObserver === 'undefined') return;

    const updatePosition = () => {
      const inset = 8;
      const composerTop = composer.getBoundingClientRect().top - scroll.getBoundingClientRect().top;
      const minTop = inset - composerTop;
      const maxTop = scroll.clientHeight - inset - bubble.offsetHeight - composerTop;
      bubble.style.top = `${Math.max(minTop, Math.min(-155, maxTop))}px`;
    };

    updatePosition();
    const observer = new ResizeObserver(updatePosition);
    observer.observe(scroll);
    observer.observe(composer);
    observer.observe(bubble);
    scroll.addEventListener('scroll', updatePosition, { passive: true });
    return () => {
      observer.disconnect();
      scroll.removeEventListener('scroll', updatePosition);
    };
  }, [scrollRef, bubbleRef, active]);
}


