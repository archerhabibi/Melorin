import { DestinationForm } from './DestinationForm.tsx';
import { TargetWizard } from './TargetPicker.tsx';
import { PanelDrawer } from './PanelDrawer.tsx';
import { PanelDetailDrawer } from './PanelDetailDrawer.tsx';
import type { Json } from '../../shared/types.ts';

export function PanelsOverlays({
  api,
  toast,
  infra,
  idx,
  drawer,
  setDrawer,
  editing,
  busy,
  save,
  toggle,
  removePanel,
  detailFor,
  setDetailFor,
  destDrawer,
  setDestDrawer,
  destPanel,
  destEditing,
  locations,
  destBusy,
  destToggle,
  removeDestination,
  wizardFor,
  setWizardFor,
}: Record<string, any>) {
  return (
    <>
      {drawer && (drawer === 'add' || editing) && (
        <PanelDrawer
          api={api}
          key={drawer}
          panel={drawer === 'add' ? null : editing}
          idx={idx}
          onClose={() => setDrawer(null)}
          onSubmit={save}
          onToggle={toggle}
          onDelete={removePanel}
          toggling={editing ? busy.has(editing.id) : false}
        />
      )}
      {detailFor && (
        <PanelDetailDrawer
          api={api}
          toast={toast}
          panel={
            ((infra.panels?.rows || []).find((x: Json) => x.id === detailFor.id) as
              { id: string; name: string } | undefined) || {
              id: String(detailFor.id),
              name: 'پنل',
            }
          }
          tab={detailFor.tab}
          onClose={() => setDetailFor(null)}
        />
      )}
      {destDrawer && destPanel && (!destDrawer.destinationId || destEditing) && (
        <DestinationForm
          key={`${destDrawer.panelId}:${destDrawer.destinationId || 'new'}`}
          api={api}
          toast={toast}
          infra={infra}
          panel={destPanel}
          destination={destEditing || null}
          locations={locations}
          toggling={destEditing ? destBusy.has(destEditing.id) : false}
          onToggle={destToggle}
          onDelete={removeDestination}
          onSaved={infra.reload}
          onClose={() => setDestDrawer(null)}
        />
      )}
      {wizardFor && (
        <TargetWizard
          api={api}
          toast={toast}
          panel={wizardFor}
          onClose={() => setWizardFor(null)}
          onDone={infra.reload}
        />
      )}
    </>
  );
}
