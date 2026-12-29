import { Fragment, useMemo, useState, type MouseEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { AlertTriangle, Layout, Square } from 'lucide-react';
import { usePOSStore } from '../store/pos-store';
import type { Table } from '../lib/table-api';
import { getMergeGroupMembers, formatMergedTableLabelFromGroup, getTableRenderGroups, sortTablesByMergeGroups } from '../lib/table-utils';
import { Spinner } from '@ury/ui';
import { Button } from '@ury/ui';
import { Badge } from '@ury/ui';
import { t } from '../i18n';
import LayoutView from '../components/LayoutView';
import TableCard from '../components/TableCard';
import MergeLinkConnector from '../components/MergeLinkConnector';
import { useFloor, useReservations, useTableActions, useTableAttention } from '../register/engine/useTableActions';
import { TableActionDialogs } from '../register/engine/components/BillActionDialogs';

const TableView = () => {
  const navigate = useNavigate();
  const { posProfile } = usePOSStore();
  const branch = posProfile?.branch ?? null;

  const attention = useTableAttention(posProfile?.tableAttention);
  const reservations = useReservations(branch);
  const floor = useFloor(branch);
  const {
    rooms, selectedRoom, selectRoom, tables, roomCounts, loadingRooms, loadingTables, error, loadTables,
  } = floor;
  const actions = useTableActions({ floor, reservations });
  const [menuOpenForTable, setMenuOpenForTable] = useState<string | null>(null);

  const handleNavigateToPOS = async (tableName: string) => {
    if (await actions.openTable(tableName)) navigate('/register');
  };

  const handlePreviewTable = (table: Table, event?: MouseEvent<HTMLButtonElement>) => {
    event?.stopPropagation();
    handleNavigateToPOS(table.name);
  };

  const handlePrintTable = (table: Table, event: MouseEvent<HTMLButtonElement>) => {
    event.stopPropagation();
    void actions.print(table);
  };

  const tablesToDisplay = useMemo(() => sortTablesByMergeGroups(tables), [tables]);

  const tableRenderGroups = useMemo(() => getTableRenderGroups(tablesToDisplay), [tablesToDisplay]);

  const renderTableCard = (table: Table, className?: string) => {
    const mergeMembers = getMergeGroupMembers(table, tables);
    const mergeGroupLabel =
      mergeMembers.length > 1 ? formatMergedTableLabelFromGroup(mergeMembers) : undefined;
    const canTransferTable = actions.canTransfer(table);

    const isReservedLock = reservations.lockedByTable.has(table.name);
    const upcomingRes = reservations.upcomingByTable.get(table.name) || null;
    const activeRes = reservations.lockedByTable.get(table.name) || null;

    return (
    <TableCard
      key={table.name}
      table={table}
      isReserved={isReservedLock}
      upcomingReservation={upcomingRes}
      activeReservation={activeRes}
      reservationEnabled={reservations.enabled}
      mergeGroupLabel={mergeGroupLabel}
      className={className}
      menuOpen={menuOpenForTable === table.name}
      onMenuOpenChange={(open) => setMenuOpenForTable(open ? table.name : null)}
      onMerge={() => actions.openMerge(table)}
      onUnmerge={() => actions.openUnmerge(table)}
      onTransferTable={canTransferTable ? () => void actions.openTransfer(table) : undefined}
      onTransferCaptain={() => void actions.openCaptainTransfer(table)}
      showCaptainTransfer={actions.showCaptainTransfer}
      onReserve={reservations.enabled ? () => actions.openReservation(table) : undefined}
      onNavigate={() => handleNavigateToPOS(table.name)}
      onPreview={(event) => handlePreviewTable(table, event)}
      onPrint={(event) => handlePrintTable(table, event)}
      isPrinting={actions.printingTable === table.name}
      attentionThresholdMinutes={attention.attentionThresholdMinutes}
      serverTimeOffsetMs={attention.serverTimeOffsetMs}
      nowMs={attention.nowMs}
    />
    );
  };

  const hasRooms = rooms.length > 0;
  const showGridSkeleton = loadingTables || !selectedRoom;

  const [isLayoutView, setIsLayoutView] = useState(false);

  const handleLayoutView = () => {
    if (selectedRoom) {
      loadTables(selectedRoom, { useCache: false });
    }
    setIsLayoutView(true);
  };

  if (isLayoutView && selectedRoom) {
    return (
      <LayoutView
        selectedRoom={selectedRoom}
        tables={tablesToDisplay}
        onBackToGrid={() => setIsLayoutView(false)}
        onRefresh={() => loadTables(selectedRoom, { useCache: false })}
      />
    );
  }

  return (
    <div className="flex flex-col h-full">
      <div className="p-4 bg-white border-b border-border">
        <div className="max-w-screen-xl mx-auto">
          <div className="flex flex-col gap-3">
            <div className="flex justify-between items-start gap-4">
              <div className="flex flex-wrap gap-2">
                {loadingRooms && (
                  <div className="flex-1 min-w-[160px]">
                    <Spinner message={t('common.loading_rooms')} />
                  </div>
                )}

                {!loadingRooms && !hasRooms && (
                  <div className="flex items-center gap-2 text-gray-500 text-sm">
                    <AlertTriangle className="w-4 h-4" />
                    {t('tables.no_rooms_for_branch')}
                  </div>
                )}

                {rooms.map((room) => (
                  <Button
                    key={room.name}
                    variant="tab"
                    data-selected={selectedRoom === room.name}
                    onClick={() => selectRoom(room.name)}
                    className="h-fit"
                  >
                    {room.name}
                    {typeof roomCounts[room.name] === 'number' ? (
                      <Badge variant="outline" className="ms-2 bg-white/60">
                        {roomCounts[room.name]}
                      </Badge>
                    ) : null}
                  </Button>
                ))}
              </div>

              <div className="flex-shrink-0">
                <Button
                  variant="tab"
                  className="flex items-center gap-2 text-sm"
                  onClick={() => handleLayoutView()}
                >
                  <Layout className="w-4 h-4" />
                  {t('tables.layout_view')}
                </Button>
              </div>
            </div>
          </div>
        </div>
      </div>

      <div className="flex-1 overflow-auto bg-gray-50 p-6">
        <div className="max-w-screen-xl mx-auto h-full">
          {error && !loadingTables ? (
            <div className="h-full flex flex-col items-center justify-center gap-3 text-red-500">
              <AlertTriangle className="w-10 h-10" />
              <p>{error}</p>
            </div>
          ) : showGridSkeleton ? (
            <Spinner message={t('common.loading_tables')} />
          ) : tablesToDisplay.length === 0 ? (
            <div className="h-full flex flex-col items-center justify-center gap-3 text-gray-500">
              <Square className="w-10 h-10" />
              <p>{t('tables.no_tables_found')}</p>
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-4 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 pb-40">
              {tableRenderGroups.map((group) =>
                group.length === 1 ? (
                  renderTableCard(group[0])
                ) : (
                  <div
                    key={group.map((t) => t.name).join('-')}
                    className="col-span-full flex flex-wrap items-stretch gap-y-2 rounded-lg border border-blue-200/70 bg-blue-50/40 p-2"
                  >
                    {group.map((table, index) => (
                      <Fragment key={table.name}>
                        {renderTableCard(
                          table,
                          'min-w-[9.5rem] flex-1 basis-[calc(50%-1.5rem)] sm:basis-[calc(33.333%-1.5rem)] md:min-w-[10rem] md:max-w-[14rem]'
                        )}
                        {index < group.length - 1 && (
                          <MergeLinkConnector
                            leftTable={table.name}
                            rightTable={group[index + 1].name}
                          />
                        )}
                      </Fragment>
                    ))}
                  </div>
                )
              )}
            </div>
          )}
        </div>
      </div>

      <TableActionDialogs actions={actions} />

      {/* Status Legend */}
      <div className="fixed bottom-[4.5rem] w-full p-4 bg-white border-t border-border">
        <div className="max-w-screen-xl mx-auto">
          <div className="flex items-center justify-center gap-6 text-sm">
            <div className="flex items-center gap-2">
              <div className="w-4 h-4 bg-emerald-50 border border-emerald-300 rounded"></div>
              <span>{t('tables.available')}</span>
            </div>
            <div className="flex items-center gap-2">
              <div className="w-4 h-4 bg-amber-50 border border-amber-400 rounded"></div>
              <span>{t('tables.occupied')}</span>
            </div>
            <div className="flex items-center gap-2">
              <div className="w-4 h-4 bg-blue-50/40 border border-blue-200/70 rounded"></div>
              <span>{t('tables.merged')}</span>
            </div>
            {reservations.enabled && (
              <div className="flex items-center gap-2">
                <div className="w-4 h-4 bg-primary-50 border border-primary-400 rounded"></div>
                <span>{t('tables.reserved_badge')}</span>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

export default TableView;
