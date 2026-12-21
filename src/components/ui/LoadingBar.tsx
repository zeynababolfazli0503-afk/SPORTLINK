import { useEffect, useState } from 'react';
import { useLocation } from 'react-router-dom';

export function LoadingBar() {
  const location = useLocation();
  const [state, setState] = useState<'idle' | 'active' | 'done'>('idle');

  useEffect(() => {
    setState('active');
    const doneTimer = window.setTimeout(() => setState('done'), 140);
    const idleTimer = window.setTimeout(() => setState('idle'), 440);
    return () => {
      window.clearTimeout(doneTimer);
      window.clearTimeout(idleTimer);
    };
  }, [location.pathname, location.search]);

  const className =
    state === 'active'
      ? 'top-loading-bar is-active'
      : state === 'done'
        ? 'top-loading-bar is-done'
        : 'top-loading-bar';

  return <div className={className} aria-hidden="true" />;
}
