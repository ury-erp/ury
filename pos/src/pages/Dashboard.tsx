import {
  Bell,
  Users,
  LogOut,
  Activity,
  Gauge,
  Sparkles,
  PackageSearch,
  ArrowRight,
} from 'lucide-react';
import { Badge, Card, CardContent, KpiStrip, AttentionFeed, cn } from '@ury/ui';
import type { AttentionItemProps } from '@ury/ui';
import { useState, useEffect } from 'react';
import { usePOSStore } from '../store/pos-store';
import { formatCurrency, shouldMaskAmounts } from '@ury/core';
import { useRootStore } from '../store/root-store';
import { getOpenPosOpeningEntries, type OpenPosOpeningEntry } from '../lib/pos-closing-api';
import InsightFeed from '../components/dashboard/InsightFeed';
import AskBar from '../components/chat/AskBar';
import { t, tData, tUser, tNotification, ltrFraction } from '../i18n';

// Helper function to format relative time
function getRelativeTime(creationDate: string): string {
  const now = new Date();
  const date = new Date(creationDate);
  const diffMs = now.getTime() - date.getTime();
  const diffMins = Math.floor(diffMs / 60000);
  const diffHours = Math.floor(diffMs / 3600000);
  const diffDays = Math.floor(diffMs / 86400000);

  if (diffMins < 1) return t('dashboard.relative_just_now');
  if (diffMins < 60) return t('dashboard.relative_min_ago', { n: diffMins });
  if (diffHours < 24) return t('dashboard.relative_hr_ago', { n: diffHours });
  return t('dashboard.relative_days_ago', { n: diffDays });
}

// Helper to format ETA minutes into readable time
function formatETA(minutes: number | null): string {
  if (minutes === null) return t('dashboard.eta_holds');
  if (minutes <= 90) return `~${t('dashboard.minutes_short', { n: minutes })}`;
  const hours = Math.floor(minutes / 60);
  const mins = minutes % 60;
  return `~${t('dashboard.hours_short', { n: hours })} ${mins > 0 ? t('dashboard.minutes_short', { n: mins }) : ''}`.trim();
}

// Helper to format date for open sessions display
function formatOpenSessionDate(dateString: string): string {
  try {
    const date = new Date(dateString);
    const now = new Date();
    const diffMs = now.getTime() - date.getTime();
    const diffHours = Math.floor(diffMs / 3600000);
    const diffMins = Math.floor((diffMs % 3600000) / 60000);

    if (diffHours === 0) return t('dashboard.session_ago_mins', { m: diffMins });
    if (diffHours < 24) return t('dashboard.session_ago_hours', { h: diffHours, m: diffMins });
    return date.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
  } catch {
    return dateString;
  }
}

/**
 * One table moves through five stages during service, and the same five colours
 * have to read identically in the legend, in the bars and in the summary line.
 * Declaring them once — on the token ramps rather than raw palette classes —
 * is what lets a cashier learn the colour language on this screen and carry it
 * to the Tables screen.
 */
type StageKey = 'open' | 'seated' | 'fired' | 'served' | 'over';

interface StageConfig {
  key: StageKey;
  labelKey: string;
  bar: string;
  chip: string;
  dot: string;
}

const STAGES: StageConfig[] = [
  { key: 'open', labelKey: 'dashboard.stage_open', bar: 'bg-gray-300', chip: 'bg-gray-100 text-gray-700 ring-gray-200', dot: 'bg-gray-400' },
  { key: 'seated', labelKey: 'dashboard.stage_seated', bar: 'bg-primary-200', chip: 'bg-primary-50 text-primary-700 ring-primary-200', dot: 'bg-primary-200' },
  { key: 'fired', labelKey: 'dashboard.stage_fired', bar: 'bg-primary-400', chip: 'bg-primary-50 text-primary-800 ring-primary-300', dot: 'bg-primary-400' },
  { key: 'served', labelKey: 'dashboard.stage_served', bar: 'bg-primary-700', chip: 'bg-primary-100 text-primary-900 ring-primary-400', dot: 'bg-primary-700' },
  { key: 'over', labelKey: 'dashboard.stage_over', bar: 'bg-destructive', chip: 'bg-red-50 text-red-700 ring-red-200', dot: 'bg-destructive' },
];

const STAGE_BY_KEY = Object.fromEntries(STAGES.map((s) => [s.key, s])) as Record<StageKey, StageConfig>;

/**
 * Every panel on this page is the same object: an icon chip, a title, optional
 * trailing meta, then body. Hand-rolling that header nine times is what made
 * the old page read as nine unrelated boxes.
 */
function Panel({
  icon: Icon,
  title,
  meta,
  tone = 'neutral',
  children,
  className,
}: {
  icon: React.ElementType;
  title: string;
  meta?: React.ReactNode;
  tone?: 'neutral' | 'primary';
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <Card padding="none" className={cn('bg-white', className)}>
      <CardContent className="p-5 pt-5">
        <div className="mb-4 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <span
              className={cn(
                'flex h-7 w-7 shrink-0 items-center justify-center rounded-md',
                tone === 'primary' ? 'bg-primary-50 text-primary' : 'bg-gray-100 text-gray-500'
              )}
            >
              <Icon className="h-4 w-4" />
            </span>
            <h2 className="text-sm font-semibold text-gray-900">{title}</h2>
          </div>
          {meta ? <div className="text-xs font-medium text-gray-500">{meta}</div> : null}
        </div>
        {children}
      </CardContent>
    </Card>
  );
}

function PanelState({ kind, children }: { kind: 'loading' | 'error' | 'empty'; children: React.ReactNode }) {
  return (
    <p className={cn('text-sm', kind === 'error' ? 'text-destructive' : 'text-gray-500')}>{children}</p>
  );
}

export default function Dashboard() {
  const { posProfile } = usePOSStore();
  const { user } = useRootStore();
  // Roles on the POS Profile's `role_masked_for_amounts` do not see sales figures.
  const maskSales = shouldMaskAmounts(user, posProfile);
  const [stats, setStats] = useState<any[]>([]);
  const [serviceLine, setServiceLine] = useState<any[]>([]);
  const [shiftMetrics, setShiftMetrics] = useState<any>(null);
  const [baseline, setBaseline] = useState<any>(null);
  const [floorLoad, setFloorLoad] = useState<any[]>([]);
  const [runningLow, setRunningLow] = useState<any[]>([]);
  const [needsAttention, setNeedsAttention] = useState<AttentionItemProps[]>([]);
  const [notifications, setNotifications] = useState<any[]>([]);
  const [openEntries, setOpenEntries] = useState<OpenPosOpeningEntry[]>([]);
  const [statsLoading, setStatsLoading] = useState(false);
  const [serviceLineLoading, setServiceLineLoading] = useState(false);
  const [metricsLoading, setMetricsLoading] = useState(false);
  const [floorLoadLoading, setFloorLoadLoading] = useState(false);
  const [runningLowLoading, setRunningLowLoading] = useState(false);
  const [needsAttentionLoading, setNeedsAttentionLoading] = useState(false);
  const [notificationsLoading, setNotificationsLoading] = useState(false);
  const [openEntriesLoading, setOpenEntriesLoading] = useState(false);
  const [statsError, setStatsError] = useState<string | null>(null);
  const [serviceLineError, setServiceLineError] = useState<string | null>(null);
  const [metricsError, setMetricsError] = useState<string | null>(null);
  const [floorLoadError, setFloorLoadError] = useState<string | null>(null);
  const [runningLowError, setRunningLowError] = useState<string | null>(null);
  const [needsAttentionError, setNeedsAttentionError] = useState<string | null>(null);
  const [notificationsError, setNotificationsError] = useState<string | null>(null);
  const [openEntriesError, setOpenEntriesError] = useState<string | null>(null);

  useEffect(() => {
    if (!posProfile?.branch) return;

    const fetchDashboardData = async () => {
      const { call } = await import('@ury/core');

      // Fetch dashboard stats
      setStatsLoading(true);
      setStatsError(null);
      try {
        const statsRes = await call.get('ury.ury.api.ury_dashboard.get_dashboard_stats', {
          branch: posProfile.branch
        });
        const statsData = statsRes.message;
        setStats([
          {
            label: t('dashboard.stat_todays_sales'),
            value: maskSales || statsData.sales_masked ? '—' : formatCurrency(statsData.todays_sales)
          },
          {
            label: t('dashboard.stat_orders_today'),
            value: String(statsData.orders_today)
          },
          {
            label: t('dashboard.stat_avg_order_value'),
            value: formatCurrency(statsData.avg_order_value)
          },
          {
            label: t('dashboard.stat_active_tables'),
            value: ltrFraction(statsData.active_tables, statsData.total_tables)
          }
        ]);
      } catch (err) {
        setStatsError(t('dashboard.error_load_stats'));
        console.error('Error fetching stats:', err);
      } finally {
        setStatsLoading(false);
      }

      // Fetch service line
      setServiceLineLoading(true);
      setServiceLineError(null);
      try {
        const serviceRes = await call.get('ury.ury.api.ury_service_line.get_service_line', {
          branch: posProfile.branch
        });
        const serviceData = Array.isArray(serviceRes.message) ? serviceRes.message : [];
        setServiceLine(serviceData);
      } catch (err) {
        setServiceLineError(t('dashboard.service_line_error'));
        console.error('Error fetching service line:', err);
      } finally {
        setServiceLineLoading(false);
      }

      // Fetch shift metrics and baseline
      setMetricsLoading(true);
      setMetricsError(null);
      try {
        const metricsRes = await call.get('ury.ury.api.ury_dashboard.get_shift_metrics', {
          branch: posProfile.branch
        });
        setShiftMetrics(metricsRes.message);

        const baselineRes = await call.get('ury.ury.api.ury_dashboard.get_baseline', {
          branch: posProfile.branch
        });
        setBaseline(baselineRes.message);
      } catch (err) {
        setMetricsError(t('dashboard.baseline_error'));
        console.error('Error fetching metrics:', err);
      } finally {
        setMetricsLoading(false);
      }

      // Fetch floor load
      setFloorLoadLoading(true);
      setFloorLoadError(null);
      try {
        const floorRes = await call.get('ury.ury.api.ury_dashboard.get_floor_load', {
          branch: posProfile.branch
        });
        const floorData = Array.isArray(floorRes.message) ? floorRes.message : [];
        setFloorLoad(floorData);
      } catch (err) {
        setFloorLoadError(t('dashboard.floor_load_error'));
        console.error('Error fetching floor load:', err);
      } finally {
        setFloorLoadLoading(false);
      }

      // Fetch running low items
      setRunningLowLoading(true);
      setRunningLowError(null);
      try {
        const runningRes = await call.get('ury.ury.api.ury_service_line.get_running_low', {
          branch: posProfile.branch
        });
        const runningData = Array.isArray(runningRes.message) ? runningRes.message : [];
        setRunningLow(runningData);
      } catch (err) {
        setRunningLowError(t('dashboard.running_low_error'));
        console.error('Error fetching running low:', err);
      } finally {
        setRunningLowLoading(false);
      }

      // Fetch needs attention
      setNeedsAttentionLoading(true);
      setNeedsAttentionError(null);
      try {
        const attentionRes = await call.get('ury.ury.api.ury_dashboard.get_needs_attention', {
          branch: posProfile.branch
        });
        const attentionData = attentionRes.message;
        if (Array.isArray(attentionData) && attentionData.length > 0) {
          const processedAttention: AttentionItemProps[] = attentionData.map((item) => ({
            severity: item.severity === 'high' ? 'blocking' : 'warning',
            title: item.message
          }));
          setNeedsAttention(processedAttention);
        } else {
          setNeedsAttention([]);
        }
      } catch (err) {
        setNeedsAttentionError(t('dashboard.error_load_attention'));
        console.error('Error fetching needs attention:', err);
      } finally {
        setNeedsAttentionLoading(false);
      }

      // Fetch recent notifications
      setNotificationsLoading(true);
      setNotificationsError(null);
      try {
        const params = new URLSearchParams({
          doctype: 'Notification Log',
          fields: JSON.stringify(['name', 'subject', 'creation']),
          order_by: 'creation desc',
          limit_page_length: '10'
        });
        const notificationsRes = await fetch(
          `/api/method/frappe.client.get_list?${params.toString()}`
        );
        if (!notificationsRes.ok) throw new Error('Failed to fetch notifications');
        const notificationsData = await notificationsRes.json();
        const processedNotifications = (notificationsData.message || []).map((notif: any) => ({
          id: notif.name,
          message: notif.subject,
          timestamp: getRelativeTime(notif.creation)
        }));
        setNotifications(processedNotifications);
      } catch (err) {
        setNotificationsError(t('dashboard.notifications_error'));
        console.error('Error fetching notifications:', err);
      } finally {
        setNotificationsLoading(false);
      }
    };

    fetchDashboardData();
  }, [posProfile?.branch, maskSales]);

  // Fetch open sessions
  useEffect(() => {
    if (!posProfile?.name) return;

    const fetchOpenEntries = async () => {
      setOpenEntriesLoading(true);
      setOpenEntriesError(null);
      try {
        const data = await getOpenPosOpeningEntries(posProfile.name);
        setOpenEntries(data);
      } catch (err) {
        setOpenEntriesError(t('dashboard.open_sessions_error'));
        console.error('Error fetching open entries:', err);
      } finally {
        setOpenEntriesLoading(false);
      }
    };

    fetchOpenEntries();
  }, [posProfile?.name]);

  // Calculate max minutes for service line bar height
  const maxMinutes = Math.max(90, ...serviceLine.filter(t => t.minutes !== null).map((t: any) => t.minutes), 1);
  const maxTableCount = Math.max(...floorLoad.map((f: any) => f.table_count), 1);

  const stageCounts = STAGES.map((stage) => ({
    ...stage,
    count: serviceLine.filter((t: any) => t.stage === stage.key).length,
  }));
  const overCount = stageCounts.find((s) => s.key === 'over')?.count ?? 0;

  const salesHidden = maskSales || Boolean(shiftMetrics?.sales_masked) || Boolean(baseline?.sales_masked);

  return (
    <div className="h-full overflow-y-auto bg-gray-50">
      <div className="mx-auto max-w-screen-2xl p-6 space-y-5">
        {/* Page header — states where you are and that the numbers are live. */}
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold text-gray-900">{t('dashboard.title')}</h1>
            <p className="mt-0.5 text-sm text-gray-500">
              {posProfile?.branch ? `${tData(posProfile.branch)} · ` : ''}{t('dashboard.live_status')}
            </p>
          </div>
          <div className="flex items-center gap-3">
            {/* Ask bar (PLAN.md item 6) — opens the shared ChatWidget pre-focused,
                also reachable via the global ⌘K shortcut. Additive only: does not
                replace or restructure anything else on this page. */}
            <AskBar />
            <span className="inline-flex items-center gap-1.5 rounded-full bg-white px-2.5 py-1 text-xs font-medium text-gray-600 ring-1 ring-gray-200">
              <span className="relative flex h-2 w-2">
                <span className="absolute inline-flex h-2 w-2 animate-ping rounded-full bg-success-500 opacity-60" />
                <span className="relative inline-flex h-2 w-2 rounded-full bg-success-600" />
              </span>
              {t('dashboard.live_badge')}
            </span>
          </div>
        </div>

        {/* AI insight feed ("Act now") — surfaces HUF's generated insights
            above the manual attention/stat rows below. */}
        <InsightFeed branch={posProfile?.branch} />

        {/* Attention feed — uses V3 design system AttentionFeed component
            for consistent styling and severity indicators. */}
        {needsAttentionError ? (
          <div className="rounded-lg border border-border bg-white p-4 text-sm text-destructive">
            {t('dashboard.error_load_attention')}
          </div>
        ) : needsAttentionLoading ? null : (
          <AttentionFeed title={t('dashboard.needs_attention')} items={needsAttention} />
        )}

        {/* Stat row */}
        {statsError ? (
          <div className="text-sm text-destructive">{t('dashboard.error_load_stats_inline')}</div>
        ) : statsLoading ? (
          <div className="h-12 animate-pulse rounded-lg border border-border bg-white" />
        ) : (
          <div className="border-b border-border pb-4">
            <KpiStrip items={stats} />
          </div>
        )}

        {/* Service Line — the operational heart of the screen. */}
        <Panel
          icon={Activity}
          title={t('dashboard.service_line_title')}
          tone="primary"
          meta={
            overCount > 0 ? (
              <Badge size="tag" variant="tagDestructive" className="gap-[5px]">
                <span className="h-[5px] w-[5px] shrink-0 rounded-full bg-current" />
                <span className="font-mono tabular-nums">{overCount}</span> {t('dashboard.service_line_over_badge')}
              </Badge>
            ) : serviceLine.length > 0 ? (
              t('dashboard.service_line_tables_tracked', { count: serviceLine.length })
            ) : undefined
          }
        >
          {serviceLineError ? (
            <PanelState kind="error">{t('dashboard.service_line_error')}</PanelState>
          ) : serviceLineLoading ? (
            <PanelState kind="loading">{t('dashboard.service_line_loading')}</PanelState>
          ) : serviceLine.length === 0 ? (
            <PanelState kind="empty">{t('dashboard.service_line_empty')}</PanelState>
          ) : (
            <div>
              {/*
                Legend chips, not 12px dots. Each stage carries its live count,
                so the legend doubles as the shift summary and a cashier reads
                "4 fired, 1 over" without decoding a bar chart.
              */}
              <div className="mb-[14px] flex flex-wrap gap-1.5">
                {stageCounts.map((stage) => {
                  const stageVariant: 'default' | 'tagAccent' | 'tagDestructive' =
                    stage.key === 'over' ? 'tagDestructive' :
                    stage.key === 'open' ? 'default' :
                    'tagAccent';
                  return (
                    <Badge
                      key={stage.key}
                      size="tag"
                      variant={stageVariant}
                      className={stage.count === 0 ? 'opacity-45' : ''}
                    >
                      <span className={cn('h-[5px] w-[5px] shrink-0 rounded-full', stage.dot)} />
                      {t(stage.labelKey)}
                      <span className="font-mono tabular-nums font-semibold">{stage.count}</span>
                    </Badge>
                  );
                })}
              </div>

              {/* Bars */}
              <div className="flex items-end gap-2 overflow-x-auto border-b border-border pb-3">
                {serviceLine.map((table: any, idx: number) => {
                  const stage = STAGE_BY_KEY[table.stage as StageKey] ?? STAGE_BY_KEY.open;
                  const isOver = table.stage === 'over';
                  const barHeight = table.minutes !== null ? (table.minutes / maxMinutes) * 100 : 5;

                  return (
                    <div
                      key={idx}
                      className="flex w-14 shrink-0 flex-col items-center"
                      title={`${tData(table.table)} · ${t(stage.labelKey)}${table.minutes !== null ? ` · ${t('dashboard.minutes_short', { n: table.minutes })}` : ''}`}
                    >
                      <span
                        className={cn(
                          'mb-1 h-4 text-xs font-semibold tabular-nums',
                          isOver ? 'text-destructive' : 'text-gray-500'
                        )}
                      >
                        {table.minutes !== null ? table.minutes : ''}
                      </span>
                      <div className="flex h-28 w-full items-end justify-center rounded-md bg-gray-100/70 p-1">
                        <div
                          className={cn(
                            'w-full rounded-sm transition-all duration-200 ease-out',
                            stage.bar,
                            isOver && 'ring-2 ring-destructive/25'
                          )}
                          style={{ height: `${barHeight}%`, minHeight: '6px' }}
                        />
                      </div>
                      <span
                        className={cn(
                          'mt-1.5 w-full break-words rounded px-1 py-0.5 text-center text-[11px] font-medium leading-tight',
                          isOver ? 'bg-red-50 text-red-700' : 'text-gray-600'
                        )}
                      >
                        {tData(table.table)}
                      </span>
                    </div>
                  );
                })}
              </div>

              {overCount > 0 && (
                <p className="mt-3 text-sm font-medium text-destructive">
                  {overCount === 1
                    ? t('dashboard.service_line_overdue_warning', { count: overCount })
                    : t('dashboard.service_line_overdue_warning_plural', { count: overCount })}
                </p>
              )}
            </div>
          )}
        </Panel>

        {/* Two-column layout */}
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-[1fr_340px]">
          {/* Left column */}
          <div className="space-y-5">
            <Panel
              icon={Gauge}
              title={t('dashboard.baseline_title')}
              meta={baseline?.sample_days > 0 ? t('dashboard.baseline_sample_days', { days: baseline.sample_days }) : undefined}
            >
              {metricsError ? (
                <PanelState kind="error">{t('dashboard.baseline_error')}</PanelState>
              ) : metricsLoading ? (
                <PanelState kind="loading">{t('dashboard.baseline_loading')}</PanelState>
              ) : !shiftMetrics || !baseline ? (
                <PanelState kind="empty">{t('dashboard.baseline_empty')}</PanelState>
              ) : (
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                  <MetricTile
                    label={t('dashboard.metric_sales')}
                    value={salesHidden ? '—' : formatCurrency(shiftMetrics.sales)}
                    delta={
                      !salesHidden && baseline.sample_days > 0 && baseline.median_sales
                        ? {
                            up: shiftMetrics.sales >= baseline.median_sales,
                            text: `${shiftMetrics.sales >= baseline.median_sales ? '+' : ''}${(((shiftMetrics.sales - baseline.median_sales) / baseline.median_sales) * 100).toFixed(0)}%`,
                            against: formatCurrency(baseline.median_sales),
                          }
                        : undefined
                    }
                  />
                  <MetricTile
                    label={t('dashboard.metric_covers')}
                    value={String(shiftMetrics.covers)}
                    delta={
                      baseline.sample_days > 0
                        ? {
                            up: shiftMetrics.covers >= baseline.median_covers,
                            text: `${shiftMetrics.covers >= baseline.median_covers ? '+' : ''}${shiftMetrics.covers - baseline.median_covers}`,
                            against: String(baseline.median_covers),
                          }
                        : undefined
                    }
                  />
                  <MetricTile label={t('dashboard.metric_avg_per_cover')} value={formatCurrency(shiftMetrics.avg_per_cover)} />
                  <MetricTile
                    label={t('dashboard.metric_avg_ticket')}
                    value={shiftMetrics.avg_ticket_minutes !== null ? t('dashboard.minutes_short', { n: shiftMetrics.avg_ticket_minutes }) : '—'}
                  />
                </div>
              )}
            </Panel>

            <Panel icon={PackageSearch} title={t('dashboard.running_low_title')}>
              {runningLowError ? (
                <PanelState kind="error">{t('dashboard.running_low_error')}</PanelState>
              ) : runningLowLoading ? (
                <PanelState kind="loading">{t('dashboard.running_low_loading')}</PanelState>
              ) : runningLow.length === 0 ? (
                <PanelState kind="empty">{t('dashboard.running_low_empty')}</PanelState>
              ) : (
                <div className="space-y-3.5">
                  {runningLow.map((item, idx) => {
                    const pct = Math.min((item.remaining / (item.remaining + item.qty_sold_today)) * 100, 100);
                    const critical = item.eta_minutes !== null && item.eta_minutes <= 60;
                    return (
                      <div key={idx}>
                        <div className="mb-1.5 flex items-center justify-between gap-2">
                          <span className="truncate text-sm font-medium text-gray-900">{item.item_name}</span>
                          <Badge
                            size="tag"
                            variant={critical ? 'tagDestructive' : 'tagWarning'}
                            className="shrink-0 font-mono tabular-nums"
                          >
                            {formatETA(item.eta_minutes)}
                          </Badge>
                        </div>
                        <div className="h-2 w-full overflow-hidden rounded-full bg-gray-200">
                          <div
                            className={cn('h-full rounded-full', critical ? 'bg-destructive' : 'bg-warning-400')}
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                        {item.data_quality_issue && (
                          <p className="mt-1 text-xs text-gray-500">({t('dashboard.running_low_stock_review')})</p>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </Panel>
          </div>

          {/* Right rail */}
          <div className="space-y-5">
            <Panel icon={Users} title={t('dashboard.floor_load_title')}>
              {floorLoadError ? (
                <PanelState kind="error">{t('dashboard.floor_load_error')}</PanelState>
              ) : floorLoadLoading ? (
                <PanelState kind="loading">{t('dashboard.floor_load_loading')}</PanelState>
              ) : floorLoad.length === 0 ? (
                <PanelState kind="empty">{t('dashboard.floor_load_empty')}</PanelState>
              ) : (
                <div className="space-y-3">
                  {floorLoad.map((waiter, idx) => (
                    <div key={idx}>
                      <div className="mb-1 flex items-center justify-between gap-2">
                        <span className="truncate text-sm font-medium text-gray-700">{tUser(waiter.waiter)}</span>
                        <span className="shrink-0 text-xs font-semibold tabular-nums text-gray-500">
                          {waiter.table_count}
                        </span>
                      </div>
                      <div className="h-2 w-full overflow-hidden rounded-full bg-gray-200">
                        <div
                          className="h-full rounded-full bg-primary"
                          style={{ width: `${(waiter.table_count / maxTableCount) * 100}%` }}
                        />
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </Panel>

            <Panel
              icon={LogOut}
              title={t('dashboard.open_sessions_title')}
              meta={openEntries.length > 0 ? t('dashboard.open_sessions_count', { count: openEntries.length }) : undefined}
            >
              {openEntriesError ? (
                <PanelState kind="error">{t('dashboard.open_sessions_error')}</PanelState>
              ) : openEntriesLoading ? (
                <PanelState kind="loading">{t('dashboard.open_sessions_loading')}</PanelState>
              ) : openEntries.length === 0 ? (
                <PanelState kind="empty">{t('dashboard.open_sessions_empty')}</PanelState>
              ) : (
                <div>
                  <div className="space-y-1.5">
                    {openEntries.slice(0, 5).map((entry) => (
                      <div
                        key={entry.name}
                        className="flex items-center justify-between gap-2 rounded-md bg-gray-50 px-2.5 py-2"
                      >
                        <span className="truncate text-xs font-medium text-gray-900">{tUser(entry.user)}</span>
                        <span className="shrink-0 text-xs text-gray-500">
                          {formatOpenSessionDate(entry.period_start_date)}
                        </span>
                      </div>
                    ))}
                  </div>
                  {openEntries.length > 5 && (
                    <p className="py-2 text-center text-xs text-gray-500">{t('dashboard.open_sessions_more', { count: openEntries.length - 5 })}</p>
                  )}
                  <a
                    href="/pos/open-entries"
                    className="mt-3 flex items-center justify-center gap-1 border-t border-border pt-2.5 text-xs font-semibold text-primary hover:text-primary-600"
                  >
                    {t('dashboard.open_sessions_view_all')}
                    <ArrowRight className="h-3.5 w-3.5" />
                  </a>
                </div>
              )}
            </Panel>

            <Panel
              icon={Sparkles}
              title={t('dashboard.shift_brief_title')}
              meta={
                <span className="rounded bg-primary-50 px-1.5 py-0.5 text-[11px] font-bold uppercase tracking-wide text-primary ring-1 ring-primary-200">
                  HUF
                </span>
              }
            >
              <p className="text-sm text-gray-500">
                {t('dashboard.shift_brief_placeholder')}
              </p>
            </Panel>

            <Panel icon={Bell} title={t('dashboard.notifications_title')}>
              {notificationsError ? (
                <PanelState kind="error">{t('dashboard.notifications_error')}</PanelState>
              ) : notificationsLoading ? (
                <PanelState kind="loading">{t('dashboard.notifications_loading')}</PanelState>
              ) : notifications.length === 0 ? (
                <PanelState kind="empty">{t('dashboard.notifications_empty')}</PanelState>
              ) : (
                <div className="divide-y divide-gray-100">
                  {notifications.map((notification) => (
                    <div key={notification.id} className="flex items-start justify-between gap-2 py-2 first:pt-0 last:pb-0">
                      <p className="text-xs leading-relaxed text-gray-700">{tNotification(notification.message)}</p>
                      <span className="shrink-0 whitespace-nowrap text-xs text-gray-400">
                        {notification.timestamp}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </Panel>
          </div>
        </div>
      </div>
    </div>
  );
}

function MetricTile({
  label,
  value,
  delta,
}: {
  label: string;
  value: string;
  delta?: { up: boolean; text: string; against: string };
}) {
  return (
    <div className="rounded-lg bg-gray-50 p-3 ring-1 ring-gray-100">
      <p className="text-xs font-medium text-gray-500">{label}</p>
      <p className="mt-1 text-xl font-semibold tabular-nums text-gray-900">{value}</p>
      {delta ? (
        <p className="mt-1 flex flex-wrap items-baseline gap-1 text-xs">
          <span
            className={cn(
              'font-semibold tabular-nums',
              delta.up ? 'text-success-600' : 'text-destructive'
            )}
          >
            {delta.up ? '▲' : '▼'} {delta.text}
          </span>
          <span className="text-gray-400">{t('dashboard.metric_vs')} {delta.against}</span>
        </p>
      ) : null}
    </div>
  );
}
