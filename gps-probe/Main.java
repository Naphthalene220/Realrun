package local.gps.probe;

import android.app.Activity;
import android.os.*;
import android.location.*;
import android.widget.*;
import android.view.*;
import android.text.InputType;
import android.util.Log;
import com.amap.api.location.*;
import java.util.Locale;

public class Main extends Activity {
    LocationManager lm;
    AMapLocationClient client;
    EditText key;
    TextView gps, amap, status;
    Handler timer = new Handler(Looper.getMainLooper());
    boolean active, pendingDual;
    long start, lastGps;
    int n, m, generation;
    String boundKey;
    int reports, visible, used, firstFix;
    boolean registered;
    final GnssStatus.Callback gnss = new GnssStatus.Callback() {
        @Override public void onFirstFix(int ms) {
            if (active) firstFix=ms;
        }
        @Override public void onSatelliteStatusChanged(GnssStatus s) {
            if (!active) return;
            reports++;
            visible=s.getSatelliteCount();
            used=0;
            for(int i=0;i<visible;i++) if(s.usedInFix(i)) used++;
        }
    };

    String satellites() {
        return " reports="+reports+" visible="+visible+" used="+used+" ttffMs="+firstFix;
    }

    void quality(AMapLocation l) {
        AMapLocationQualityReport q=l.getLocationQualityReport();
        if(q==null) {
            Log.i("GpsProbe","Quality #"+m+" missing");
            amap.append("\nSDK 未提供质量报告");
            return;
        }
        String advice=q.getAdviseMessage();
        if(advice==null) advice="";
        // Only log Chinese advice text, without identifiers or numeric data.
        String safe=advice.replaceAll("[^一-龥，。；：]+"," ").trim();
        Log.i("GpsProbe","Quality #"+m+" status="+q.getGPSStatus()+" sdkSv="+q.getGPSSatellites()
            +" wifi="+q.isWifiAble()+" network="+q.getNetworkType()+" netMs="+q.getNetUseTime()
            +" advice="+(safe.isEmpty()?"-":safe));
        amap.append("\nGPS 状态 "+q.getGPSStatus()+" · 卫星 "+q.getGPSSatellites()
            +" · "+q.getNetworkType()+" · Wi-Fi "+(q.isWifiAble()?"开":"关"));
        if(!advice.isEmpty()) amap.append("\n"+advice);
    }
    final LocationListener listener = l -> {
        if (!active) return;
        lastGps = SystemClock.elapsedRealtime();
        show(gps, "GPS", ++n, l, satellites());
    };

    TextView label(LinearLayout box, String s, int size) {
        TextView t = new TextView(this);
        t.setTextSize(size);
        t.setTextColor(0xff153349);
        t.setText(s);
        t.setPadding(0,14,0,14);
        box.addView(t);
        return t;
    }

    void button(LinearLayout box, String s, Runnable action) {
        Button b = new Button(this);
        b.setText(s);
        b.setOnClickListener(v -> action.run());
        box.addView(b);
    }

    public void onCreate(Bundle b) {
        super.onCreate(b);
        lm = getSystemService(LocationManager.class);
        ScrollView scroll = new ScrollView(this);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(42,100,42,100);
        scroll.addView(box);
        setContentView(scroll);
        label(box,"GPS 对照测试",24);
        label(box,"Android GPS  /  高德定位 6.5.1    ·    60 秒",15);
        status = label(box,"仅前台采样，离开页面自动停止",16);
        gps = label(box,"系统 GPS    等待采样",16);
        amap = label(box,"高德 SDK    等待采样",16);
        key = new EditText(this);
        key.setHint("高德 Android Key（仅本次使用）");
        key.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        key.setSingleLine(true);
        key.setSaveEnabled(false);
        key.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        box.addView(key);
        label(box,"对照测试将调用高德定位服务，可能发送位置、设备和网络信息。坐标仅在界面展示，诊断日志不记录坐标或 Key。",14);
        button(box,"阅读高德隐私政策",()->startActivity(new android.content.Intent("android.intent.action.VIEW", android.net.Uri.parse("https://lbs.amap.com/pages/privacy/"))));
        button(box,"同意高德隐私政策并开始对照",()->begin(true));
        button(box,"仅测系统 GPS",()->begin(false));
        button(box,"停止采样",this::stop);
    }

    void begin(boolean dual) {
        if (checkSelfPermission(android.Manifest.permission.ACCESS_FINE_LOCATION)!=0) {
            pendingDual=dual;
            requestPermissions(new String[]{android.Manifest.permission.ACCESS_COARSE_LOCATION,android.Manifest.permission.ACCESS_FINE_LOCATION},1);
            return;
        }
        stop();
        final int id=++generation;
        active=true;
        start=SystemClock.elapsedRealtime();
        n=m=0;
        lastGps=0;
        gps.setText("系统 GPS    等待采样");
        amap.setText(dual?"高德 SDK    等待采样":"高德 SDK    未启用");
        status.setText("采样中 · 60 秒后自动停止");
        timer.postDelayed(this::stop,60000);
        reports=0;
        visible=used=firstFix=-1;
        registered=lm.registerGnssStatusCallback(getMainExecutor(),gnss);
        Log.i("GpsProbe","Start dual="+dual+" gnssRegistered="+registered+" provider="+lm.isProviderEnabled("gps"));
        lm.requestLocationUpdates("gps",1000,0,listener);
        if (!dual) return;
        String token=key.getText().toString().trim();
        if (boundKey!=null && !boundKey.equals(token)) {
            amap.setText("更换 Key 请完全关闭并重启应用");
            return;
        }
        try {
            AMapLocationClient.updatePrivacyShow(this,true,true);
            AMapLocationClient.updatePrivacyAgree(this,true);
            if (!token.isEmpty()) AMapLocationClient.setApiKey(token);
            boundKey=token;
            client=new AMapLocationClient(getApplicationContext());
            AMapLocationClientOption o=new AMapLocationClientOption();
            o.setLocationMode(AMapLocationClientOption.AMapLocationMode.Hight_Accuracy);
            o.setNeedAddress(true);
            o.setOnceLocation(false);
            o.setWifiActiveScan(true);
            o.setMockEnable(false);
            o.setInterval(2000);
            o.setHttpTimeOut(80000);
            client.setLocationOption(o);
            client.setLocationListener(l -> runOnUiThread(()->{
                if(!active || id!=generation || l==null) return;
                String extra=" code="+l.getErrorCode()+" type="+l.getLocationType()+" gpsGapMs="+
                    (lastGps==0?-1:SystemClock.elapsedRealtime()-lastGps);
                show(amap,"AMap",++m,l,extra);
                quality(l);
                if(l.getErrorCode()!=0) amap.append("\n"+l.getErrorInfo());
            }));
            client.startLocation();
        } catch(Exception e) {
            amap.setText("高德初始化失败 "+e.getClass().getSimpleName()+"，请检查 Key");
            Log.w("GpsProbe","init "+e.getClass().getSimpleName());
        }
    }

    void show(TextView view,String name,int count,Location l,String extra) {
        String line=String.format(Locale.US,"%s #%d t=%dms acc=%.1fm age=%dms%s",name,count,
            SystemClock.elapsedRealtime()-start,l.hasAccuracy()?l.getAccuracy():-1,
            l.getElapsedRealtimeNanos()>0?SystemClock.elapsedRealtime()-l.getElapsedRealtimeNanos()/1000000:-1,extra);
        Log.i("GpsProbe",line);
        view.setText(line);
        if (!(l instanceof AMapLocation) || ((AMapLocation)l).getErrorCode()==0)
            view.append(String.format(Locale.US,"\n%.6f, %.6f  %s",l.getLatitude(),l.getLongitude(),
                l instanceof AMapLocation?((AMapLocation)l).getCoordType():"WGS84"));
    }

    public void onRequestPermissionsResult(int request,String[] p,int[] results) {
        super.onRequestPermissionsResult(request,p,results);
        if(checkSelfPermission(android.Manifest.permission.ACCESS_FINE_LOCATION)==0) begin(pendingDual);
        else status.setText("需要前台精确定位权限");
    }

    void stop() {
        if(!active) return;
        active=false;
        timer.removeCallbacksAndMessages(null);
        lm.removeUpdates(listener);
        if(registered) lm.unregisterGnssStatusCallback(gnss);
        Log.i("GpsProbe","End gps="+n+" amap="+m+satellites());
        if(client!=null){client.stopLocation();client.onDestroy();client=null;}
        status.setText("已停止 · 系统 "+n+" 次，高德 "+m+" 次");
    }
    protected void onStop(){stop();super.onStop();}
}
