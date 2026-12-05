const R=6371.0088,rad=Math.PI/180;
function tm(lon,lat,lon0,lat0){const l=(lon-lon0)*rad,p=lat*rad,b=Math.cos(p)*Math.sin(l);return [0.5*R*Math.log((1+b)/(1-b)),R*(Math.atan2(Math.tan(p),Math.cos(l))-lat0*rad)];}
const pts=JSON.parse(require('fs').readFileSync(0,'utf8'));let w=0;for(const [lo,la,x,y] of pts){const [a,b]=tm(lo,la,15.5,62.5);w=Math.max(w,Math.hypot(a-x,b-y));}console.log('max JS vs Python',w,'km over',pts.length);
