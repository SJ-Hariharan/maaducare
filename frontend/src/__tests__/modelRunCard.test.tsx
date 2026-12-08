import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { I18nProvider } from '../i18n'
import { ModelRunCard } from '../components/ModelRunCard'
import type { ModelRunOut } from '../api/types'

afterEach(() => { cleanup(); vi.restoreAllMocks(); localStorage.setItem('mc.lang', 'en') })
const base: ModelRunOut = { id:'r1',recording_id:'rec1',animal_id:'a1',media_asset_ids:[],task:'lameness',status:'ok',model:{name:'mc-lameness',version:'1.0.0',sha256:'abc'},quality:{decision:'accepted',checks:[],reason:null},output:{gait_score:2.9,scale:'UBC 1–5 expert gait score',category:'possible_concern'},uncertainty:{interval_80:[2.3,3.5]},failure_reason:null,limitations:['limit.lameness_small_training_set'],next_step:'next.lameness.possible_concern',created_at:'2026-12-07',corrections:[],identity:null }
function renderCard(run: ModelRunOut, props: Partial<React.ComponentProps<typeof ModelRunCard>> = {}) { localStorage.setItem('mc.lang','en'); const qc=new QueryClient(); return render(<QueryClientProvider client={qc}><I18nProvider><ModelRunCard run={run} {...props}/></I18nProvider></QueryClientProvider>) }
describe('ModelRunCard', () => {
  it('renders ok model/version, measurement, interval, limitations and next step', () => { renderCard(base); expect(screen.getByText('mc-lameness · 1.0.0')).toBeInTheDocument(); expect(screen.getByText('2.9 / 5')).toBeInTheDocument(); expect(screen.getByText('80%: 2.3–3.5')).toBeInTheDocument(); expect(screen.getByText(/training set is small/)).toBeInTheDocument() })
  it('renders abstained reason, unavailable and error without inventing values', () => {
    renderCard({...base,status:'abstained',quality:{decision:'rejected',checks:[],reason:'too_dark'},output:{}}); expect(screen.getByText(/too dark/)).toBeInTheDocument()
    const { unmount } = renderCard({...base,status:'not_run',model:null,quality:{decision:'rejected',checks:[],reason:null},output:{}}); expect(screen.getByText(/model is unavailable/)).toBeInTheDocument(); unmount()
    renderCard({...base,status:'error',model:null,quality:{decision:'rejected',checks:[],reason:null},output:{},failure_reason:'next.model.error'}); expect(screen.getByText(/could not process/)).toBeInTheDocument()
  })
  it('posts an identity decision with candidate and note', async () => {
    const fetchSpy=vi.spyOn(globalThis,'fetch').mockResolvedValue(new Response(JSON.stringify({}),{status:200,headers:{'Content-Type':'application/json'}}))
    const identity={id:'q1',run_id:'r1',status:'candidates' as const,gallery_scope:{farm_ids_count:1,animals_count:1,templates_count:1},thresholds:{accept:.9,review:.8},candidates:[{animal_id:'a2',animal_label:'Lakshmi',farm_id:'f1',similarity:.87,band:'above_review_threshold' as const,reference_media:[{asset_id:'m1',thumb_url:'/ref.jpg'}]}],query_media:{asset_id:'m2',thumb_url:'/query.jpg'},decision:'undecided' as const,decision_by:null,decision_note:null,decided_at:null}
    const run={...base,task:'muzzle_embed' as const,identity}
    renderCard(run); fireEvent.change(screen.getAllByLabelText('Note').at(-1)!,{target:{value:'Checked in person'}}); fireEvent.click(screen.getByText('Confirm'))
    await waitFor(()=>expect(fetchSpy).toHaveBeenCalled()); expect(fetchSpy.mock.calls[0][0]).toBe('/api/v1/identity-queries/q1/decision'); expect(JSON.parse(String(fetchSpy.mock.calls[0][1]?.body))).toMatchObject({decision:'confirmed',candidate_animal_id:'a2',note:'Checked in person'})
  })
  it('posts a vet correction value and note', async () => {
    const fetchSpy=vi.spyOn(globalThis,'fetch').mockResolvedValue(new Response(JSON.stringify({id:'c1'}),{status:200,headers:{'Content-Type':'application/json'}}))
    renderCard(base,{canCorrect:true}); fireEvent.change(screen.getByLabelText('Corrected value'),{target:{value:'3.5'}}); fireEvent.change(screen.getAllByLabelText('Note').at(-1)!,{target:{value:'Examined at walk'}}); fireEvent.click(screen.getByText('Save correction'))
    await waitFor(()=>expect(fetchSpy).toHaveBeenCalled()); expect(fetchSpy.mock.calls[0][0]).toBe('/api/v1/model-runs/r1/corrections'); expect(JSON.parse(String(fetchSpy.mock.calls[0][1]?.body))).toEqual({value:3.5,note:'Examined at walk'})
  })
})
