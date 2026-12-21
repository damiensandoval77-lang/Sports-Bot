"""Exercise the deployed timeout without leaving an intercepted request pending."""

def stalled_feed_deadline(page):
    pattern = "**/__audit_stalled_feed__*"
    pending = []
    def handler(route):
        pending.append(route)
    page.route(pattern, handler)
    try:
        return page.evaluate("""async () => {
          const started=performance.now(), deadline=120, tasks=[];
          let controlMs=null, observer;
          if(globalThis.PerformanceObserver?.supportedEntryTypes?.includes('longtask')){
            observer=new PerformanceObserver(list=>tasks.push(...list.getEntries()));
            observer.observe({type:'longtask',buffered:false});
          }
          const control=setTimeout(()=>{controlMs=performance.now()-started;},deadline);
          let rejected=false,error=null,elapsedMs;
          try {
            await fetchData(new URL('__audit_stalled_feed__',location.href).href,'json',deadline);
          } catch(failure) {
            rejected=true;error=String(failure.message);
          } finally {
            elapsedMs=performance.now()-started;
            clearTimeout(control);
            if(observer){tasks.push(...observer.takeRecords());observer.disconnect();}
          }
          return {rejected,error,elapsed_ms:elapsedMs,control_timer_ms:controlMs,
            page_hidden:document.hidden,long_tasks:tasks.filter(t=>t.startTime+t.duration>=started)
              .slice(-8).map(t=>({offset_ms:Math.round(t.startTime-started),duration_ms:Math.round(t.duration)}))};
        }""")
    finally:
        # AbortController settles the browser fetch, but the Playwright route
        # still needs a terminal action before its browser context is closed.
        for route in pending:
            route.abort("aborted")
        page.unroute(pattern, handler)
