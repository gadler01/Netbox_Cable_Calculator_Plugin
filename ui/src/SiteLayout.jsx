import { useState, useRef, useEffect, useMemo, useCallback } from "react";
import { groupRowsByLocation, isCrossLocationBridge } from "./floorplan.js";

const SCALE = 2; // same true-width scale as FloorPlan.jsx
const ROW_H = 72;
// Gap drawn between rows follows each row's "gap to next row" (same rule as FloorPlan.jsx).
const aislePx = row => { const v=parseFloat(row&&row.aisleAfter); return Math.min(200,Math.max(16,(Number.isFinite(v)?v:48)*0.8)); };
const xBOf = b => (b.xB===undefined||b.xB===null||b.xB==="") ? (b.x||0) : b.xB;
const TRAY_Y = 12;
const GROUP_HEADER_H = 28;
const ROW_COLORS = ["#e8f4fd","#e8fdf0","#fdf8e8","#fdeae8","#f0e8fd","#e8fdfd"];
const rowColor = idx => ROW_COLORS[idx % ROW_COLORS.length];
const inToPx = inches => inches*SCALE;

function rowLabel(row) {
  return `${row.locationName || "Site-level"} — ${row.label}`;
}

function CrossLocationBridgeForm({rows, bridge, onSave, onCancel}) {
  const firstOther = rows.find(r => r.id !== (rows[0] && rows[0].id) && r.locationId !== (rows[0] && rows[0].locationId));
  const [form, setForm] = useState(bridge || {
    label: "", x: 120,
    rowIdA: (rows[0] && rows[0].id) || "",
    rowIdB: (firstOther || rows[1] || {}).id || "",
    lengthIn: 36, pathType: "copper",
  });
  const [error, setError] = useState(null);
  const set = (k,v) => setForm(f=>({...f,[k]:v}));
  const rowById = id => rows.find(r=>r.id===id);
  const trySave = () => {
    const a = rowById(form.rowIdA), b = rowById(form.rowIdB);
    if (!a || !b) { setError("Pick a row on both ends."); return; }
    if ((a.locationId ?? null) === (b.locationId ?? null)) {
      setError("Both ends are in the same location — use that location's own Floor plan tab for this bridge.");
      return;
    }
    onSave(form);
  };
  return (
    <div className="card mb-2">
      <div className="card-body p-2">
        <div className="row g-2 align-items-end">
          <div className="col-2"><label className="form-label mb-1" style={{fontSize:11}}>Label</label>
            <input className="form-control form-control-sm" value={form.label} onChange={e=>set("label",e.target.value)} placeholder="Inter-location run"/></div>
          <div className="col-1"><label className="form-label mb-1" style={{fontSize:11}} title="Where the path leaves the From row, in inches along that row">From row x (in)</label>
            <input type="number" className="form-control form-control-sm" value={form.x} onChange={e=>set("x",parseFloat(e.target.value)||0)}/></div>
          <div className="col-1"><label className="form-label mb-1" style={{fontSize:11}} title="Where the path enters the To row, in inches along that row">To row x (in)</label>
            <input type="number" className="form-control form-control-sm" value={xBOf(form)} onChange={e=>set("xB",parseFloat(e.target.value)||0)}/></div>
          <div className="col-1"><label className="form-label mb-1" style={{fontSize:11}} title="Cable run between the two locations, from the From row's tray to the To row's tray">Distance (in)</label>
            <input type="number" className="form-control form-control-sm" value={form.lengthIn} onChange={e=>set("lengthIn",parseFloat(e.target.value)||36)}/></div>
          <div className="col-2"><label className="form-label mb-1" style={{fontSize:11}}>Path type</label>
            <select className="form-select form-select-sm" value={form.pathType||"copper"} onChange={e=>set("pathType",e.target.value)}>
              <option value="copper">Copper / ladder rack</option>
              <option value="fiber">Fiber tray</option>
            </select></div>
          <div className="col-2"><label className="form-label mb-1" style={{fontSize:11}}>From row</label>
            <select className="form-select form-select-sm" value={form.rowIdA} onChange={e=>set("rowIdA",e.target.value)}>
              {rows.map(r=><option key={r.id} value={r.id}>{rowLabel(r)}</option>)}</select></div>
          <div className="col-2"><label className="form-label mb-1" style={{fontSize:11}}>To row</label>
            <select className="form-select form-select-sm" value={form.rowIdB} onChange={e=>set("rowIdB",e.target.value)}>
              {rows.map(r=><option key={r.id} value={r.id}>{rowLabel(r)}</option>)}</select></div>
          <div className="col-1 d-flex gap-1">
            <button className="btn btn-primary btn-sm" onClick={trySave}>Save</button>
            <button className="btn btn-outline-secondary btn-sm" onClick={onCancel}>X</button>
          </div>
        </div>
        {error && <div className="alert alert-warning py-1 mt-2 mb-0" style={{fontSize:11}}>{error}</div>}
      </div>
    </div>
  );
}

// Distances between two locations, used only for cables between them that
// no bridge route joins (instead of flagging "no bridge").
function LocationDistances({locations, links, setLinks}) {
  const locs = locations||[];
  const name = id => (locs.find(l=>String(l.id)===String(id))||{}).name || ("Location "+id);
  const [a,setA] = useState(""), [b,setB] = useState(""), [d,setD] = useState("");
  const [error,setError] = useState(null);
  const same = (l,x,y) => (String(l.locA)===String(x)&&String(l.locB)===String(y))||(String(l.locA)===String(y)&&String(l.locB)===String(x));
  const add = () => {
    const v = parseFloat(d);
    if (!a||!b||a===b) { setError("Pick two different locations."); return; }
    if (!Number.isFinite(v)||v<0) { setError("Enter a distance in inches."); return; }
    setLinks((links||[]).filter(l=>!same(l,a,b)).concat([{locA:Number(a),locB:Number(b),distanceIn:v}]));
    setA(""); setB(""); setD(""); setError(null);
  };
  const update = (l,v) => { const n=parseFloat(v); if (!Number.isFinite(n)||n<0||n===l.distanceIn) return;
    setLinks((links||[]).map(x=>x===l?{...x,distanceIn:n}:x)); };
  return (
    <div className="card mb-2"><div className="card-body p-2" style={{fontSize:12}}>
      <div className="fw-semibold mb-1">Distances between locations</div>
      <div className="text-muted mb-2" style={{fontSize:11}}>
        The cable run between racks in two locations. Used only when no bridge connects them; a bridge always wins.
      </div>
      {(links||[]).map((l,i)=>(
        <div key={i} className="d-flex align-items-center gap-2 mb-1">
          <span style={{minWidth:260}}>{name(l.locA)} &harr; {name(l.locB)}</span>
          <input type="number" min="0" className="form-control form-control-sm" style={{width:90}}
            defaultValue={l.distanceIn} key={l.locA+"-"+l.locB+":"+l.distanceIn}
            onBlur={e=>update(l,e.target.value)} onKeyDown={e=>{if(e.key==="Enter") e.target.blur();}}/>
          <span className="text-muted">in ({(l.distanceIn/12).toFixed(1)} ft)</span>
          <button type="button" className="btn btn-sm btn-outline-danger" style={{fontSize:12,padding:"1px 8px"}}
            onClick={()=>setLinks((links||[]).filter(x=>x!==l))}>Delete</button>
        </div>
      ))}
      <div className="d-flex align-items-center gap-2 mt-1 flex-wrap">
        <select className="form-select form-select-sm" style={{width:200}} value={a} onChange={e=>setA(e.target.value)}>
          <option value="">Location…</option>{locs.map(l=><option key={l.id} value={l.id}>{l.name}</option>)}</select>
        <span>&harr;</span>
        <select className="form-select form-select-sm" style={{width:200}} value={b} onChange={e=>setB(e.target.value)}>
          <option value="">Location…</option>{locs.map(l=><option key={l.id} value={l.id}>{l.name}</option>)}</select>
        <input type="number" min="0" className="form-control form-control-sm" style={{width:90}} placeholder="inches" value={d} onChange={e=>setD(e.target.value)}/>
        <button type="button" className="btn btn-sm btn-outline-primary" onClick={add}>Add distance</button>
      </div>
      {error&&<div className="text-danger mt-1" style={{fontSize:11}}>{error}</div>}
    </div></div>
  );
}

export default function SiteLayout({racks, layout, bridges, setBridges, locations, siteName, setLocationLinks}) {
  const canvasRef = useRef(null);
  const [canvasWidth, setCanvasWidth] = useState(900);
  const [addingBridge, setAddingBridge] = useState(false);
  const [editBridge, setEditBridge] = useState(null);

  useEffect(()=>{
    if (!canvasRef.current) return;
    const obs = new ResizeObserver(([e])=>setCanvasWidth(e.contentRect.width));
    obs.observe(canvasRef.current);
    return ()=>obs.disconnect();
  },[]);

  // Site-level rows (locationId null) are leftovers from before this view
  // existed - nothing here can place racks in them - so hide them unless a
  // rack is actually positioned in one.
  const rows = useMemo(()=>{
    const usedRowIds = new Set(Object.values(layout.rackPositions||{}).map(p=>p.rowId));
    return (layout.rows||[]).filter(r=>r.locationId!=null || usedRowIds.has(r.id));
  },[layout.rows, layout.rackPositions]);
  const rackMap = useMemo(()=>Object.fromEntries((racks||[]).map(r=>[r.id,r])),[racks]);
  const groups = useMemo(()=>groupRowsByLocation(rows),[rows]);

  const { rowBandMap, rowBandList, groupHeaders, totalH } = useMemo(()=>{
    let y = 0, counter = 0;
    const bandList = [];
    const headers = [];
    groups.forEach(g => {
      headers.push({ y, label: g.locationName, key: g.key });
      y += GROUP_HEADER_H;
      g.rows.forEach(row => {
        bandList.push({ ...row, bandY: y, aisleY: y+ROW_H, color: rowColor(counter) });
        counter++;
        y += ROW_H + aislePx(row);
      });
    });
    return {
      rowBandMap: Object.fromEntries(bandList.map(b=>[b.id,b])),
      rowBandList: bandList,
      groupHeaders: headers,
      totalH: y,
    };
  },[groups]);

  const positionedRacks = useMemo(()=>Object.keys(layout.rackPositions||{}).map(idStr=>{
    const id = parseInt(idStr);
    const pos = layout.rackPositions[idStr];
    const rack = rackMap[id]; if (!rack) return null;
    const band = rowBandMap[pos.rowId]; if (!band) return null;
    const wPx = inToPx(rack.width_in||24);
    const xPx = inToPx(pos.x)-wPx/2;
    return { id, rack, band, wPx, xPx };
  }).filter(Boolean),[layout.rackPositions, rackMap, rowBandMap]);

  const crossBridges = useMemo(()=>(bridges||[]).filter(b=>isCrossLocationBridge(rows,b)),[bridges,rows]);

  const coveredLocationIds = new Set(groups.map(g=>g.locationId).filter(id=>id!=null).map(String));
  const missingLocations = (locations||[]).filter(l=>!coveredLocationIds.has(String(l.id)));

  const saveBridgeFn = useCallback((form)=>{
    const id = editBridge || ("sitebridge-"+Date.now());
    const updated = editBridge
      ? (bridges||[]).map(b=>b.id===editBridge?{...form,id}:b)
      : (bridges||[]).concat([{...form,id}]);
    setBridges(updated);
    setAddingBridge(false); setEditBridge(null);
  },[editBridge,bridges,setBridges]);

  const deleteBridge = useCallback((id)=>{
    setBridges((bridges||[]).filter(b=>b.id!==id));
  },[bridges,setBridges]);

  const contentW = Math.max(0, ...positionedRacks.map(r=>r.xPx+r.wPx), ...crossBridges.map(b=>inToPx(Math.max(b.x||0,xBOf(b))))) + 80;
  const svgW = Math.max(canvasWidth, 600, contentW);
  const svgH = Math.max(totalH, 120);

  const distances = setLocationLinks ? (
    <LocationDistances locations={locations} links={layout.locationLinks||[]} setLinks={setLocationLinks}/>
  ) : null;

  if (rows.length===0) {
    return (
      <div>{distances}
      <div className="alert alert-info py-3" style={{fontSize:13}}>
        No location in {siteName||"this site"} has a saved floor plan yet. Open a specific location's
        Floor plan tab and use "Add unplaced racks from NetBox" (or arrange racks manually) so it shows up here.
      </div></div>
    );
  }

  return (
    <div>
      <div className="d-flex gap-2 align-items-center mb-2 flex-wrap">
        <button className="btn btn-outline-primary btn-sm" onClick={()=>{setAddingBridge(true);setEditBridge(null);}}>+ Add cross-location bridge</button>
        <span className="text-muted ms-2" style={{fontSize:12}}>
          Read-only overview of every location's floor plan. Drag racks and edit rows from that location's own Floor plan tab.
        </span>
      </div>

      {missingLocations.length>0&&(
        <div className="alert alert-warning py-2" style={{fontSize:12}}>
          {missingLocations.length} location{missingLocations.length!==1?"s":""} with no saved floor plan yet, so not shown below: {missingLocations.map(l=>l.name).join(", ")}.
        </div>
      )}

      {distances}

      {(addingBridge||editBridge)&&(
        <CrossLocationBridgeForm rows={rows}
          bridge={editBridge?bridges.find(b=>b.id===editBridge):null}
          onSave={saveBridgeFn}
          onCancel={()=>{setAddingBridge(false);setEditBridge(null);}}/>
      )}

      {crossBridges.length>0&&(
        <div className="d-flex gap-2 flex-wrap mb-2">
          {crossBridges.map(b=>(
            <div key={b.id} className="badge d-flex align-items-center gap-1"
              style={{fontSize:11,fontWeight:500,...(b.pathType==="fiber"?{background:"#1D9E75",color:"#fff"}:{background:"#F5B041",color:"#212529"})}}>
              <span style={{cursor:"pointer"}} onClick={()=>setEditBridge(b.id)}>
                {b.label||("Bridge @ "+b.x+'"')} ({b.lengthIn}"{xBOf(b)!==(b.x||0)?`, x ${b.x}" to ${xBOf(b)}"`:""}) [{b.pathType==="fiber"?"Fiber":"Copper"}]
              </span>
              <button type="button" title="Delete bridge" className={`btn-close ms-1${b.pathType==="fiber"?" btn-close-white":""}`}
                style={{fontSize:8,opacity:0.9,...(b.pathType==="fiber"?{filter:"invert(1) grayscale(100%) brightness(200%)"}:{})}} onClick={()=>deleteBridge(b.id)}/>
            </div>
          ))}
        </div>
      )}

      <div ref={canvasRef} style={{overflowX:"auto",border:"1px solid #dee2e6",borderRadius:4,background:"#fff"}}>
        <svg width={svgW} height={svgH} style={{display:"block"}}>
          {groupHeaders.map(h=>(
            <g key={h.key}>
              <rect x={0} y={h.y} width={svgW} height={GROUP_HEADER_H} fill="#343a40"/>
              <text x={8} y={h.y+GROUP_HEADER_H-9} style={{fontSize:12,fill:"#fff",fontWeight:600}}>{h.label}</text>
            </g>
          ))}

          {rowBandList.map(band=>(
            <g key={band.id}>
              <rect x={0} y={band.bandY} width={svgW} height={ROW_H} fill={band.color} stroke="#dee2e6" strokeWidth={0.5}/>
              <text x={8} y={band.bandY+15} style={{fontSize:11,fill:"#6c757d",fontWeight:500}}>{band.label}</text>
              <line x1={0} y1={band.bandY+TRAY_Y-4} x2={svgW} y2={band.bandY+TRAY_Y-4} stroke="#1D9E75" strokeWidth={1} strokeDasharray="4 4" opacity={0.5}/>
              <line x1={0} y1={band.bandY+TRAY_Y+4} x2={svgW} y2={band.bandY+TRAY_Y+4} stroke="#D85A30" strokeWidth={1} strokeDasharray="4 4" opacity={0.5}/>
              {band.aisleY<totalH&&<rect x={0} y={band.aisleY} width={svgW} height={aislePx(band)} fill="#f8f9fa" stroke="#dee2e6" strokeWidth={0.5}/>}
            </g>
          ))}

          {(bridges||[]).map(b=>{
            const bandA = rowBandMap[b.rowIdA];
            const bandB = rowBandMap[b.rowIdB];
            if (!bandA||!bandB) return null;
            const cross = isCrossLocationBridge(rows,b);
            const xPx = inToPx(b.x), xPxB = inToPx(xBOf(b));
            const isFiber = b.pathType==="fiber";
            const offset = isFiber?-4:4;
            const col = cross ? (isFiber?"#1D9E75":"#D85A30") : "#adb5bd";
            const y1 = bandA.bandY+TRAY_Y+offset, y2 = bandB.bandY+TRAY_Y+offset;
            return (
              <g key={b.id} style={{cursor:cross?"pointer":"default"}} onClick={cross?()=>setEditBridge(b.id):undefined}>
                <line x1={xPx} y1={y1} x2={xPxB} y2={y2} stroke={col} strokeWidth={2} strokeDasharray={cross?"6 3":"2 3"} opacity={cross?1:0.6}/>
                <circle cx={xPx} cy={y1} r={4} fill={col}/>
                <circle cx={xPxB} cy={y2} r={4} fill={col}/>
                <text x={(xPx+xPxB)/2+6} y={(y1+y2)/2} style={{fontSize:10,fill:col,fontFamily:"monospace"}}>
                  {b.label||(b.x+'"')} {isFiber?"(F)":"(C)"}{!cross&&" · same location"}
                </text>
              </g>
            );
          })}

          {positionedRacks.map(({id,rack,band,wPx,xPx})=>(
            <g key={id}>
              <rect x={xPx} y={band.bandY+4} width={wPx} height={ROW_H-8} fill="#fff" stroke="#7F77DD" strokeWidth={1.5} rx={3}/>
              <text x={xPx+wPx/2} y={band.bandY+ROW_H/2+4} textAnchor="middle"
                transform={`rotate(-90,${xPx+wPx/2},${band.bandY+ROW_H/2})`}
                style={{fontSize:11,fill:"#333",fontFamily:"monospace",pointerEvents:"none"}}>
                {rack.name}
              </text>
              <circle cx={xPx+wPx/2} cy={band.bandY+TRAY_Y} r={3} fill="#378ADD"/>
            </g>
          ))}
        </svg>
      </div>
      <div className="text-muted mt-1" style={{fontSize:11}}>
        <span style={{color:"#1D9E75"}}>&#9632;</span> Green = fiber tray &nbsp;
        <span style={{color:"#D85A30"}}>&#9632;</span> Orange = copper/ladder rack &nbsp;&middot;&nbsp;
        Bright bridges connect two locations and are editable here &middot; faded bridges belong to one location, edit them from that location's Floor plan tab.
      </div>
    </div>
  );
}
