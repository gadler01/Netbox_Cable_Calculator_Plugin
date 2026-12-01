import { useState, useRef, useCallback, useEffect } from "react";
import { addUnplacedRacks } from "./floorplan.js";

// Racks are drawn at true width (SCALE px per inch), so racks dragged side by
// side end up as far apart as real side-by-side cabinets. Earlier versions
// drew every rack at least 160 in wide, which spaced them ~13 ft apart.
const GRID = 6;
const SCALE = 2;
const EDGE_SNAP = 8; // inches: a dragged rack this close to a neighbour sits flush
const ROW_H = 72;
// The gap drawn between rows follows each row's "aisle after" distance
// (60 in draws as 48 px, as before), kept between 16 and 200 px.
const aislePx = (row,aw) => { const v=parseFloat(row&&row.aisleAfter); return Math.min(200,Math.max(16,(Number.isFinite(v)?v:aw)*0.8)); };
const TRAY_Y = 12;
const ROW_COLORS = ["#e8f4fd","#e8fdf0","#fdf8e8","#fdeae8","#f0e8fd","#e8fdfd"];
const rowColor = idx => ROW_COLORS[idx % ROW_COLORS.length];
const snap = (val,grid) => Math.round(val/grid)*grid;
const inToPx = inches => inches*SCALE;
const pxToIn = px => px/SCALE;
const widthOf = rack => (rack && rack.width_in) || 24;

// Snap a dragged rack's centre x flush against a neighbour in the row when
// an edge is within EDGE_SNAP, else to the grid. Gaps (pillars) stay possible.
function snapRackX(x, w, others) {
  let best = null;
  others.forEach(o => {
    [o.x + o.w/2 + w/2, o.x - o.w/2 - w/2].forEach(c => {
      if (Math.abs(c - x) <= EDGE_SNAP && (best === null || Math.abs(c - x) < Math.abs(best - x))) best = c;
    });
  });
  return best !== null ? Math.round(best*10)/10 : snap(x, GRID);
}

function BridgeForm({rows, bridge, onSave, onCancel}) {
  const [form, setForm] = useState(bridge || {label:"",x:120,rowIdA:(rows[0]&&rows[0].id)||"",rowIdB:(rows[1]&&rows[1].id)||"",lengthIn:36,pathType:"copper"});
  const set = (k,v) => setForm(f=>({...f,[k]:v}));
  return (
    <div className="card mb-2">
      <div className="card-body p-2">
        <div className="row g-2 align-items-end">
          <div className="col-2"><label className="form-label mb-1" style={{fontSize:11}}>Label</label>
            <input className="form-control form-control-sm" value={form.label} onChange={e=>set("label",e.target.value)} placeholder="Bridge A"/></div>
          <div className="col-2"><label className="form-label mb-1" style={{fontSize:11}}>X position (in)</label>
            <input type="number" className="form-control form-control-sm" value={form.x} onChange={e=>set("x",parseFloat(e.target.value)||0)}/></div>
          <div className="col-1"><label className="form-label mb-1" style={{fontSize:11}}>Length (in)</label>
            <input type="number" className="form-control form-control-sm" value={form.lengthIn} onChange={e=>set("lengthIn",parseFloat(e.target.value)||36)}/></div>
          <div className="col-2"><label className="form-label mb-1" style={{fontSize:11}}>Path type</label>
            <select className="form-select form-select-sm" value={form.pathType||"copper"} onChange={e=>set("pathType",e.target.value)}>
              <option value="copper">Copper / ladder rack</option>
              <option value="fiber">Fiber tray</option>
            </select></div>
          <div className="col-2"><label className="form-label mb-1" style={{fontSize:11}}>From row</label>
            <select className="form-select form-select-sm" value={form.rowIdA} onChange={e=>set("rowIdA",e.target.value)}>
              {rows.map(r=><option key={r.id} value={r.id}>{r.label}</option>)}</select></div>
          <div className="col-2"><label className="form-label mb-1" style={{fontSize:11}}>To row</label>
            <select className="form-select form-select-sm" value={form.rowIdB} onChange={e=>set("rowIdB",e.target.value)}>
              {rows.map(r=><option key={r.id} value={r.id}>{r.label}</option>)}</select></div>
          <div className="col-1 d-flex gap-1">
            <button className="btn btn-primary btn-sm" onClick={()=>onSave(form)}>Save</button>
            <button className="btn btn-outline-secondary btn-sm" onClick={onCancel}>X</button>
          </div>
        </div>
      </div>
    </div>
  );
}

// Where this location's fiber tray and ladder rack run over the cabinets,
// front to back. Saved in the floor plan (layout.trayPositions); the BOM
// and Calculator use it for the run from each cable's side to the tray.
function TrayPositions({value, defaults, onChange}) {
  const tp = value||{};
  const kinds = [["copper","Ladder rack (copper)","#D85A30"],["fiber","Fiber tray","#1D9E75"]];
  return (
    <div className="d-flex gap-4 align-items-center flex-wrap mb-2 p-2 border rounded" style={{fontSize:12}}>
      <span className="fw-semibold">Overhead paths run over the cabinets':</span>
      {kinds.map(([k,label,col])=>(
        <div key={k} className="d-flex align-items-center gap-2">
          <span style={{color:col,fontWeight:600}}>{label}</span>
          <div className="btn-group btn-group-sm" role="group" aria-label={label}>
            {["front","middle","rear"].map(pos=>(
              <button key={pos} type="button" title={`${label} over the ${pos} of the cabinets`}
                className={`btn ${tp[k]===pos?"btn-primary":"btn-outline-secondary"}`}
                style={{fontSize:12,padding:"1px 10px"}}
                onClick={()=>onChange({...tp,[k]:pos})}>{pos[0].toUpperCase()+pos.slice(1)}</button>
            ))}
          </div>
          {!tp[k]&&<span className="text-muted" style={{fontSize:11}}>not set, using {defaults[k]}</span>}
        </div>
      ))}
    </div>
  );
}

export default function FloorPlan({racks,layout,setLayout,onSave,bridges,setBridges,aisleWidth,trayDefaults}) {
  const aw = Number(aisleWidth) || 60; // configured aisle width: default gap for rows with none set
  const canvasRef = useRef(null);
  const dragging = useRef(null);
  const [addingBridge,setAddingBridge] = useState(false);
  const [editBridge,setEditBridge] = useState(null);
  const [canvasWidth,setCanvasWidth] = useState(900);
  const [selected,setSelected] = useState(null); // rack id picked by clicking it
  const [notice,setNotice] = useState("");

  useEffect(()=>{
    if (!canvasRef.current) return;
    const obs = new ResizeObserver(([e])=>setCanvasWidth(e.contentRect.width));
    obs.observe(canvasRef.current);
    return ()=>obs.disconnect();
  },[]);

  const rackMap = {};
  racks.forEach(r=>{rackMap[r.id]=r;});

  let bandTop = 0;
  const rowBands = layout.rows.map((row,i)=>{
    const band={...row, bandY:bandTop, aisleY:bandTop+ROW_H, aisleH:aislePx(row,aw), color:rowColor(i)};
    bandTop += ROW_H+band.aisleH;
    return band;
  });
  const totalH = bandTop;

  const positionedRacks = Object.keys(layout.rackPositions).map(idStr=>{
    const id=parseInt(idStr); const pos=layout.rackPositions[idStr];
    const rack=rackMap[id]; if(!rack) return null;
    const band=rowBands.find(b=>b.id===pos.rowId); if(!band) return null;
    const wPx=inToPx(widthOf(rack));
    const xPx=inToPx(pos.x)-wPx/2;
    return {id,rack,pos,band,wPx,xPx};
  }).filter(Boolean);

  const positionedIds = new Set(Object.keys(layout.rackPositions).map(Number));
  const unpositioned = racks.filter(r=>!positionedIds.has(r.id));

  const onMouseDown = useCallback((e,rackId)=>{
    e.preventDefault();
    const rect=canvasRef.current.getBoundingClientRect();
    dragging.current={rackId,startXPx:e.clientX-rect.left,startYPx:e.clientY-rect.top,moved:false,
      startX:(layout.rackPositions[rackId]&&layout.rackPositions[rackId].x)||0};
  },[layout]);

  const onMouseMove = useCallback((e)=>{
  if (!dragging.current) return;
  const rect=canvasRef.current.getBoundingClientRect();
  const xPx=e.clientX-rect.left; const yPx=e.clientY-rect.top;
  // Under 4 px of movement it's a click (select), not a drag.
  if (!dragging.current.moved) {
    if (Math.abs(xPx-dragging.current.startXPx)<4 && Math.abs(yPx-dragging.current.startYPx)<4) return;
    dragging.current.moved=true;
  }
  const rawX=dragging.current.startX+pxToIn(xPx-dragging.current.startXPx);
  let targetRowId=layout.rackPositions[dragging.current.rackId]&&layout.rackPositions[dragging.current.rackId].rowId;
  for (let i=0;i<rowBands.length;i++){
    if (yPx>=rowBands[i].bandY&&yPx<rowBands[i].bandY+ROW_H){targetRowId=rowBands[i].id;break;}
  }
  if (targetRowId) {
    const others=Object.entries(layout.rackPositions)
      .filter(([id,p])=>p.rowId===targetRowId&&String(id)!==String(dragging.current.rackId))
      .map(([id,p])=>({x:p.x,w:widthOf(rackMap[id])}));
    const newX=snapRackX(rawX,widthOf(rackMap[dragging.current.rackId]),others);
    setLayout(prev=>{
      const rp=Object.assign({},prev.rackPositions);
      rp[dragging.current.rackId]={x:Math.max(0,newX),rowId:targetRowId};
      const next=Object.assign({},prev,{rackPositions:rp});
      dragging.current.pendingLayout = next;
      return next;
    });
  }
},[layout,rowBands,rackMap,setLayout]);

  const onMouseUp = useCallback(()=>{
  if (dragging.current){
    const savedLayout = dragging.current.pendingLayout;
    if (!dragging.current.moved) { const id=dragging.current.rackId; setSelected(s=>s===id?null:id); }
    dragging.current = null;
    if (savedLayout) {
      onSave(savedLayout);
    }
  }
},[onSave]);

  const dropOnRow = useCallback((rackId,rowId)=>{
  const rack=rackMap[rackId];
  // Place it flush against the right-hand end of the row.
  const ends=Object.entries(layout.rackPositions).filter(([,p])=>p.rowId===rowId).map(([id,p])=>p.x+widthOf(rackMap[id])/2);
  const maxX=(ends.length>0?Math.max(...ends):0)+widthOf(rack)/2;
  setLayout(prev=>{
    const rp=Object.assign({},prev.rackPositions);
    rp[rackId]={x:maxX,rowId};
    const next=Object.assign({},prev,{rackPositions:rp});
    onSave(next);
    return next;
  });
},[layout,rackMap,setLayout,onSave]);

  const saveBridgeFn = useCallback((form)=>{
    const id=editBridge||("bridge-"+Date.now());
    const updated=editBridge?bridges.map(b=>b.id===editBridge?Object.assign({},form,{id}):b):bridges.concat([Object.assign({},form,{id})]);
    setBridges(updated);
    setAddingBridge(false);setEditBridge(null);
  },[editBridge,setBridges,bridges]);

  const deleteBridge = useCallback((id)=>{
    setBridges(bridges.filter(b=>b.id!==id));
  },[setBridges,bridges]);

  const renameRow = useCallback((rowId,label)=>{
    setLayout(prev=>{
      const next={...prev,rows:prev.rows.map(r=>r.id===rowId?{...r,label}:r)};
      onSave(next);
      return next;
    });
  },[setLayout,onSave]);

  const deleteRow = useCallback((rowId)=>{
    const row=layout.rows.find(r=>r.id===rowId);
    const rackCount=Object.values(layout.rackPositions).filter(p=>p.rowId===rowId).length;
    const bridgeCount=bridges.filter(b=>b.rowIdA===rowId||b.rowIdB===rowId).length;
    const msg=`Delete "${row?row.label:rowId}"?`
      +(rackCount?` ${rackCount} rack${rackCount>1?"s":""} will become unpositioned.`:"")
      +(bridgeCount?` ${bridgeCount} bridge${bridgeCount>1?"s":""} to/from it will be removed.`:"");
    if (!window.confirm(msg)) return;
    const nextBridges=bridges.filter(b=>b.rowIdA!==rowId&&b.rowIdB!==rowId);
    // onSave first: it synchronously updates App's layoutRef before firing its
    // own network save, so the setBridges call right after (which saves using
    // that same ref) persists both the row removal and the bridge cleanup
    // together instead of two saves that only know about their own half.
    setLayout(prev=>{
      const rp={...prev.rackPositions};
      Object.keys(rp).forEach(rackId=>{ if (rp[rackId].rowId===rowId) delete rp[rackId]; });
      const next={...prev,rows:prev.rows.filter(r=>r.id!==rowId),rackPositions:rp};
      onSave(next);
      return next;
    });
    setBridges(nextBridges);
  },[layout,bridges,setLayout,onSave,setBridges]);

  // Adds only racks that aren't placed yet; existing rows, names, order,
  // positions and bridges stay as they are.
  const runAddUnplaced = ()=>{
    const res=addUnplacedRacks(racks,layout,aw);
    if (!res.added) { setNotice("Every rack is already on the floor plan."); return; }
    setLayout(res.layout); onSave(res.layout);
    setNotice(`Added ${res.added} rack${res.added>1?"s":""}`+(res.newRows?` and ${res.newRows} new row${res.newRows>1?"s":""} at the bottom (use ▲▼ to move rows)`:"")+".");
  };

  // Row order matters: neighbouring rows in a location are taken to be one
  // aisle apart. Row ids don't change, so bridges keep working.
  const withY = rows=>{ let y=0; return rows.map(r=>{const out={...r,y}; const v=parseFloat(r.aisleAfter); y+=Number.isFinite(v)?v:aw; return out;}); };
  const moveRow = (rowId,dir)=>{
    setLayout(prev=>{
      const rows=[...prev.rows]; const i=rows.findIndex(r=>r.id===rowId); const j=i+dir;
      if (i<0||j<0||j>=rows.length) return prev;
      [rows[i],rows[j]]=[rows[j],rows[i]];
      const next={...prev,rows:withY(rows)};
      onSave(next);
      return next;
    });
  };

  const removeRack = (rackId)=>{
    const rack=rackMap[rackId];
    if (!window.confirm(`Take ${rack?rack.name:"this rack"} off the floor plan? It goes back to the Unpositioned list; the rack stays in NetBox.`)) return;
    setLayout(prev=>{
      const rp={...prev.rackPositions}; delete rp[rackId];
      const next={...prev,rackPositions:rp};
      onSave(next);
      return next;
    });
    setSelected(null);
  };
  const contentW=Math.max(0,...positionedRacks.map(r=>r.xPx+r.wPx),...bridges.map(b=>inToPx(b.x||0)))+80;
  const svgW=Math.max(canvasWidth,600,contentW);
  const svgH=Math.max(totalH+ROW_H,120);

  return (
    <div>
      <div className="d-flex gap-2 align-items-center mb-2 flex-wrap">
        <button className="btn btn-outline-secondary btn-sm" onClick={runAddUnplaced}
          title="Puts racks that aren't on the floor plan yet into a matching row (or a new one). Leaves everything already placed alone.">Add unplaced racks from NetBox</button>
        <button className="btn btn-outline-primary btn-sm" onClick={()=>{setAddingBridge(true);setEditBridge(null);}}>+ Add bridge</button>
        <span className="text-muted ms-2" style={{fontSize:12}}>Drag racks to move them; click a rack to select it. Racks snap flush to their neighbours; leave a gap where there's a pillar. Grid: {GRID}" snap.</span>
      </div>

      <TrayPositions value={layout.trayPositions} defaults={trayDefaults||{fiber:"middle",copper:"middle"}}
        onChange={tp=>setLayout(prev=>{const next={...prev,trayPositions:tp}; onSave(next); return next;})}/>

      {(addingBridge||editBridge)&&(
        <BridgeForm rows={layout.rows}
          bridge={editBridge?bridges.find(b=>b.id===editBridge):null}
          onSave={saveBridgeFn}
          onCancel={()=>{setAddingBridge(false);setEditBridge(null);}}/>
      )}

      {bridges.length>0&&(
        <div className="d-flex gap-2 flex-wrap mb-2">
          {bridges.map(b=>(
            <div key={b.id} className="badge d-flex align-items-center gap-1"
              style={{fontSize:11,fontWeight:500,...(b.pathType==="fiber"?{background:"#1D9E75",color:"#fff"}:{background:"#F5B041",color:"#212529"})}}>
              <span style={{cursor:"pointer"}} onClick={()=>setEditBridge(b.id)}>
                {b.label||("Bridge @ "+b.x+'"')} ({b.lengthIn}") {b.rowIdA} to {b.rowIdB} [{b.pathType==="fiber"?"Fiber":"Copper"}]
              </span>
              <button type="button" title="Delete bridge" className={`btn-close ms-1${b.pathType==="fiber"?" btn-close-white":""}`}
                style={{fontSize:8,opacity:0.9,...(b.pathType==="fiber"?{color:"#fff",filter:"none"}:{})}} onClick={()=>deleteBridge(b.id)}/>
            </div>
          ))}
        </div>
      )}

      {unpositioned.length>0&&(
        <div className="card mb-2"><div className="card-body p-2">
          <div className="text-muted mb-1" style={{fontSize:11,fontWeight:500,textTransform:"uppercase"}}>Unpositioned racks</div>
          <div className="d-flex gap-1 flex-wrap">
            {unpositioned.map(r=>(
              <div key={r.id} className="d-flex align-items-center gap-1 border rounded p-1" style={{fontSize:11}}>
                <code>{r.name}</code>
                {layout.rows.map(row=>(
                  <button key={row.id} className="btn btn-outline-secondary btn-sm py-0 px-1" style={{fontSize:10}} onClick={()=>dropOnRow(r.id,row.id)}>{row.label}</button>
                ))}
              </div>
            ))}
          </div>
        </div></div>
      )}

      <div className="card mb-2"><div className="card-body p-2">
        <div className="text-muted mb-2" style={{fontSize:11,fontWeight:500,textTransform:"uppercase"}}>Rows</div>
        <div className="d-flex gap-3 flex-wrap align-items-center">
          {layout.rows.map((row,i)=>(
            <div key={row.id} className="d-flex align-items-center gap-1" style={{fontSize:12}}>
              <input className="form-control form-control-sm" style={{width:110,background:rowColor(i),border:"1px solid #ccc",fontWeight:500}}
                defaultValue={row.label} key={row.id+":"+row.label}
                onBlur={e=>{const v=e.target.value.trim();if(v&&v!==row.label) renameRow(row.id,v); else e.target.value=row.label;}}
                onKeyDown={e=>{if(e.key==="Enter") e.target.blur();}}/>
              <span className="text-muted" title="Cable run across the aisle from this row to the next row down">gap to next row:</span>
              <input type="number" min="0" className="form-control form-control-sm" style={{width:70}}
                defaultValue={row.aisleAfter??aw} key={row.id+":aisle:"+(row.aisleAfter??aw)}
                onBlur={e=>{
                  const v=parseFloat(e.target.value);
                  if (!Number.isFinite(v)||v<0) { e.target.value=row.aisleAfter??aw; return; }
                  if (v===(row.aisleAfter??aw)) return;
                  setLayout(prev=>{
                    const next={...prev,rows:withY(prev.rows.map(r=>r.id===row.id?{...r,aisleAfter:v}:r))};
                    onSave(next);
                    return next;
                  });
                }}
                onKeyDown={e=>{if(e.key==="Enter") e.target.blur();}}/>
              <span className="text-muted">in</span>
              <button type="button" className="btn btn-sm btn-outline-secondary" style={{fontSize:12,padding:"1px 8px",lineHeight:1.4,borderRadius:4,width:"auto",height:"auto"}}
                title="Move row up" disabled={i===0} onClick={()=>moveRow(row.id,-1)}>↑ Up</button>
              <button type="button" className="btn btn-sm btn-outline-secondary" style={{fontSize:12,padding:"1px 8px",lineHeight:1.4,borderRadius:4,width:"auto",height:"auto"}}
                title="Move row down" disabled={i===layout.rows.length-1} onClick={()=>moveRow(row.id,1)}>↓ Down</button>
              <button type="button" className="btn btn-sm btn-outline-danger" style={{fontSize:12,padding:"1px 8px",lineHeight:1.4,borderRadius:4,width:"auto",height:"auto"}}
                title="Delete row" onClick={()=>deleteRow(row.id)}>Delete</button>
            </div>
          ))}
          <button className="btn btn-outline-secondary btn-sm" onClick={()=>{
            const id="row-"+Date.now();
            setLayout(prev=>{
              const next={...prev,rows:[...prev.rows,{id,label:"Row "+(prev.rows.length+1),aisleAfter:aw}]};
              onSave(next);
              return next;
            });
          }}>+ Add row</button>
        </div>
      </div></div>

      {notice&&<div className="alert alert-info py-1 px-2 mb-2 d-flex align-items-center" style={{fontSize:12}}>
        <span className="flex-grow-1">{notice}</span>
        <button type="button" className="btn-close" style={{fontSize:9}} onClick={()=>setNotice("")}/></div>}
      {selected!=null&&rackMap[selected]&&layout.rackPositions[selected]&&(
        <div className="d-flex align-items-center gap-2 mb-2" style={{fontSize:12}}>
          <span>Selected: <code>{rackMap[selected].name}</code>
            {" "}({(layout.rows.find(r=>r.id===layout.rackPositions[selected].rowId)||{}).label}, x = {layout.rackPositions[selected].x}")</span>
          <button className="btn btn-outline-danger btn-sm py-0" onClick={()=>removeRack(selected)}>Remove from floor plan</button>
          <button className="btn btn-outline-secondary btn-sm py-0" onClick={()=>setSelected(null)}>Deselect</button>
        </div>
      )}
      <div ref={canvasRef} style={{overflowX:"auto",border:"1px solid #dee2e6",borderRadius:4,background:"#fff"}}
        onMouseMove={onMouseMove} onMouseUp={onMouseUp} onMouseLeave={onMouseUp}>
        {rowBands.length===0&&(
          <div className="text-muted text-center py-4" style={{fontSize:13}}>
            Click "Add unplaced racks from NetBox" or add rows to get started.
          </div>
        )}
        <svg width={svgW} height={svgH} style={{display:"block"}}>
          {rowBands.map(band=>(
            <g key={band.id}>
              <rect x={0} y={band.bandY} width={svgW} height={ROW_H} fill={band.color} stroke="#dee2e6" strokeWidth={0.5}/>
              <text x={8} y={band.bandY+15} style={{fontSize:11,fill:"#6c757d",fontWeight:500}}>{band.label}</text>
              <line x1={0} y1={band.bandY+TRAY_Y-4} x2={svgW} y2={band.bandY+TRAY_Y-4} stroke="#1D9E75" strokeWidth={1} strokeDasharray="4 4" opacity={0.5}/>
              <line x1={0} y1={band.bandY+TRAY_Y+4} x2={svgW} y2={band.bandY+TRAY_Y+4} stroke="#D85A30" strokeWidth={1} strokeDasharray="4 4" opacity={0.5}/>
              {band.aisleY+band.aisleH<totalH&&<g>
                <rect x={0} y={band.aisleY} width={svgW} height={band.aisleH} fill="#f8f9fa" stroke="#dee2e6" strokeWidth={0.5}/>
                <text x={8} y={band.aisleY+band.aisleH/2+4} style={{fontSize:10,fill:"#adb5bd"}}>aisle {band.aisleAfter??aw} in</text>
              </g>}
            </g>
          ))}

          {bridges.map(b=>{
            const bandA=rowBands.find(r=>r.id===b.rowIdA);
            const bandB=rowBands.find(r=>r.id===b.rowIdB);
            if (!bandA||!bandB) return null;
            const xPx=inToPx(b.x);
            const isFiber=b.pathType==="fiber";
            const offset=isFiber?-4:4;
            const col=isFiber?"#1D9E75":"#D85A30";
            const y1=bandA.bandY+TRAY_Y+offset; const y2=bandB.bandY+TRAY_Y+offset;
            return (
              <g key={b.id}>
                <line x1={xPx} y1={y1} x2={xPx} y2={y2} stroke={col} strokeWidth={2} strokeDasharray="6 3"/>
                <circle cx={xPx} cy={y1} r={4} fill={col}/>
                <circle cx={xPx} cy={y2} r={4} fill={col}/>
                <text x={xPx+6} y={(y1+y2)/2} style={{fontSize:10,fill:col,fontFamily:"monospace"}}>
                  {b.label||(b.x+'"')} {isFiber?"(F)":"(C)"}
                </text>
              </g>
            );
          })}

          {positionedRacks.map(({id,rack,band,wPx,xPx})=>(
            <g key={id} style={{cursor:"grab"}} onMouseDown={e=>onMouseDown(e,id)}>
              <rect x={xPx} y={band.bandY+4} width={wPx} height={ROW_H-8} fill={selected===id?"#fff3cd":"#fff"}
                stroke={selected===id?"#d63939":"#7F77DD"} strokeWidth={selected===id?2.5:1.5} rx={3}/>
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
        Bridges: (F) = fiber, (C) = copper &nbsp;&middot;&nbsp; Drag racks to reposition; click one to select or remove it.
      </div>
    </div>
  );
}
