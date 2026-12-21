import { useEffect, useState } from 'react';
import { useToast } from '../../context/ToastContext';

export function NetworkBanner() {
  const [isOnline, setIsOnline] = useState<boolean>(() =>
    typeof navigator !== 'undefined' ? navigator.onLine : true
  );
  const { showToast } = useToast();

  useEffect(() => {
    const handleOffline = () => setIsOnline(false);
    const handleOnline = () => {
      setIsOnline(true);
      showToast({ type: 'success', message: 'اتصال اینترنت برقرار شد.' });
    };

    window.addEventListener('offline', handleOffline);
    window.addEventListener('online', handleOnline);
    return () => {
      window.removeEventListener('offline', handleOffline);
      window.removeEventListener('online', handleOnline);
    };
  }, [showToast]);

  return (
    <div className="offline-banner" role="alert" hidden={isOnline}>
      <span>
        اتصال اینترنت قطع شده است. برخی قابلیت‌ها تا برقراری مجدد اتصال در دسترس نخواهند بود.
      </span>
    </div>
  );
}
