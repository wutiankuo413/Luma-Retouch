package local.luma.photo;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.provider.MediaStore;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import android.webkit.JavascriptInterface;
import android.webkit.WebView;
import com.google.zxing.BinaryBitmap;
import com.google.zxing.DecodeHintType;
import com.google.zxing.RGBLuminanceSource;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;
import java.io.*;
import java.net.Proxy;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import java.util.Collections;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;
import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLContext;
import javax.net.ssl.X509TrustManager;
import org.json.JSONObject;

/** Only this native bridge can reach the network. The editor itself is offline. */
final public class ComputerLink {
    static final int QR_PHOTO=64,QR_FILE=65;
    static final int MAX=24*1024*1024,CHUNK=192*1024;
    static final String ALIAS="Luma.private.connection";
    final Activity activity;
    final WebView page;
    final ExecutorService jobs=Executors.newSingleThreadExecutor();
    final SharedPreferences store;
    volatile Target paired;
    volatile HttpsURLConnection running;
    volatile boolean closed=false;
    volatile boolean active=false;
    private RandomAccessFile input,output;
    int expected;
    String mode;

    ComputerLink(Activity owner,WebView view){
        activity=owner;page=view;store=owner.getSharedPreferences("luma.local",0);
        try{
            String saved=store.getString("paired",null);
            if(saved!=null)paired=new Target(restore(saved));
        }catch(Exception ignored){store.edit().clear().apply();}
    }

    static final class Target {
        final String host,secret;
        final int port;
        final byte[] pin;
        Target(String raw)throws Exception{
            if(raw==null||raw.length()>164)throw new IOException();
            String[] fields=raw.trim().split(":",-1);
            if(fields.length!=5||!"LUMA4".equals(fields[0])||
                !fields[1].matches("[0-9]{1,3}(\\.[0-9]{1,3}){3}")||
                !fields[2].matches("[0-9]{1,5}")||!fields[3].matches("[a-zA-Z0-9_-]{43}")||
                !fields[4].matches("[a-zA-Z0-9_-]{43}"))throw new IOException();
            String[] parts=fields[1].split("\\.");
            for(String p:parts)if(Integer.parseInt(p)>255||(p.length()>1&&p.charAt(0)=='0'))throw new IOException();
            int a=Integer.parseInt(parts[0]),b=Integer.parseInt(parts[1]);
            if(!(a==10||(a==172&&b>=16&&b<=31)||(a==192&&b==168)||(a==100&&b>=64&&b<=127)))throw new IOException();
            port=Integer.parseInt(fields[2]);
            if(port<1024||port>65535)throw new IOException();
            host=fields[1];
            secret=fields[4];
            pin=Base64.decode(fields[3],Base64.URL_SAFE|Base64.NO_WRAP|Base64.NO_PADDING);
            if(pin.length!=32)throw new IOException();
        }

        HttpsURLConnection connect(String route)throws Exception{
            SSLContext context=SSLContext.getInstance("TLS");
            context.init(null,new X509TrustManager[]{new X509TrustManager(){
                public X509Certificate[] getAcceptedIssuers(){return new X509Certificate[0];}
                public void checkClientTrusted(X509Certificate[] c,String t)throws CertificateException{throw new CertificateException();}
                public void checkServerTrusted(X509Certificate[] c,String t)throws CertificateException{
                    if(c==null||c.length!=1)throw new CertificateException();
                    c[0].checkValidity();
                    try{
                        if(!MessageDigest.isEqual(pin,MessageDigest.getInstance("SHA-256").digest(c[0].getEncoded())))
                            throw new CertificateException("pin changed");
                    }catch(java.security.GeneralSecurityException bad){throw new CertificateException(bad);}
                }
            }},null);
            HttpsURLConnection connection=(HttpsURLConnection)new URL("https",host,port,route).openConnection(Proxy.NO_PROXY);
            connection.setSSLSocketFactory(context.getSocketFactory());
            connection.setInstanceFollowRedirects(false);
            connection.setUseCaches(false);
            connection.setConnectTimeout(13000);
            connection.setReadTimeout(210000);
            connection.setRequestProperty("Connection","close");
            connection.setRequestProperty("Authorization","Bearer "+secret);
            return connection;
        }
    }

    private SecretKey key()throws Exception{
        KeyStore ks=KeyStore.getInstance("AndroidKeyStore");ks.load(null);
        if(ks.containsAlias(ALIAS))return (SecretKey)ks.getKey(ALIAS,null);
        KeyGenerator gen=KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES,"AndroidKeyStore");
        gen.init(new KeyGenParameterSpec.Builder(ALIAS,KeyProperties.PURPOSE_ENCRYPT|KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build());
        return gen.generateKey();
    }

    private void persist(String ticket)throws Exception{
        Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE,key());
        String iv=Base64.encodeToString(cipher.getIV(),Base64.NO_WRAP);
        String value=Base64.encodeToString(cipher.doFinal(ticket.getBytes(StandardCharsets.UTF_8)),Base64.NO_WRAP);
        store.edit().putString("paired",iv+"."+value).apply();
    }

    private String restore(String saved)throws Exception{
        String[] a=saved.split("\\.");
        Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE,key(),new GCMParameterSpec(128,Base64.decode(a[0],Base64.NO_WRAP)));
        return new String(cipher.doFinal(Base64.decode(a[1],Base64.NO_WRAP)),StandardCharsets.UTF_8);
    }

    private void signal(String event,String text){
        if(closed)return;
        activity.runOnUiThread(()->{
            if(!closed)page.evaluateJavascript("window.lumaEvent&&window.lumaEvent("+JSONObject.quote(event)+","+JSONObject.quote(text)+")",null);
        });
    }

    @JavascriptInterface public String device(){Target t=paired;return t==null?"":t.host;}
    @JavascriptInterface public synchronized void forget(){
        if(active)return;
        paired=null;store.edit().clear().apply();discard();
    }
    @JavascriptInterface public void scan(boolean fromFile){
        activity.runOnUiThread(()->{
            if(active||closed)return;
            try {
                Intent intent=fromFile?new Intent(Intent.ACTION_OPEN_DOCUMENT).setType("image/*")
                    .addCategory(Intent.CATEGORY_OPENABLE).putExtra(Intent.EXTRA_LOCAL_ONLY,true):
                    new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
                activity.startActivityForResult(intent,fromFile?QR_FILE:QR_PHOTO);
            }catch(RuntimeException failure){signal("error","没有找到相机，请改选二维码图片或粘贴配对信息");}
        });
    }
    boolean scanResult(int request,int result,Intent data){
        if(request!=QR_PHOTO&&request!=QR_FILE)return false;
        if(result!=Activity.RESULT_OK||data==null){signal("cancel","");return true;}
        jobs.execute(()->{
            try{
                Bitmap source;
                if(request==QR_PHOTO){
                    source=(Bitmap)data.getExtras().get("data");
                }else{
                    android.net.Uri uri=data.getData();
                    if(uri==null||!"content".equals(uri.getScheme()))throw new IOException();
                    BitmapFactory.Options options=new BitmapFactory.Options();
                    options.inJustDecodeBounds=true;
                    try(InputStream stream=activity.getContentResolver().openInputStream(uri)){
                        BitmapFactory.decodeStream(stream,null,options);
                    }
                    options.inJustDecodeBounds=false;options.inSampleSize=1;
                    while(Math.max(options.outWidth,options.outHeight)/options.inSampleSize>1750)options.inSampleSize*=2;
                    try(InputStream stream=activity.getContentResolver().openInputStream(uri)){
                        source=BitmapFactory.decodeStream(stream,null,options);
                    }
                }
                int w=source.getWidth(),h=source.getHeight();
                if((long)w*h>4200000)throw new IOException();
                int[] pixels=new int[w*h];
                source.getPixels(pixels,0,w,0,0,w,h);source.recycle();
                BinaryBitmap bitmap=new BinaryBitmap(new HybridBinarizer(new RGBLuminanceSource(w,h,pixels)));
                String raw=new QRCodeReader().decode(bitmap,Collections.singletonMap(DecodeHintType.TRY_HARDER,true)).getText();
                pair(raw);
            }catch(Exception failure){signal("error","没读到配对码。让二维码占满取景框，或选择更清晰的二维码图片。");}
        });
        return true;
    }
    private static String messageFor(Exception err){
        android.util.Log.w("LumaLink","Connection failed: "+err.getClass().getSimpleName()+" "+(err.getCause()==null?"":err.getCause().getClass().getSimpleName()));
        if(err instanceof javax.net.ssl.SSLException)return "电脑身份验证失败，请核对两端时钟并重新扫码。";
        if(err instanceof java.net.SocketTimeoutException)return "电脑没有及时响应，请检查网络或等当前处理结束。";
        if(err instanceof java.net.ConnectException||err instanceof java.net.NoRouteToHostException)return "无法连接电脑。检查同一网络、电脑上是否开启连接及防火墙。";
        return "会话已过期或连接被中断，请重新扫码。";
    }
    @JavascriptInterface public synchronized void pair(String raw){
        if(active||closed)return;
        Target candidate;
        try{candidate=new Target(raw);}
        catch(Exception bad){signal("error","配对信息有误，请从电脑拾光重新获取");return;}
        active=true;
        signal("progress","正在验证电脑身份…");
        jobs.execute(()->{
            try{
                HttpsURLConnection conn=candidate.connect("/v1/ready");
                running=conn;conn.setReadTimeout(17000);
                if(conn.getResponseCode()!=200)throw new IOException();
                try(DataInputStream response=new DataInputStream(conn.getInputStream())){
                    byte[] bytes=new byte[5];response.readFully(bytes);
                    if(!"LUMA4".equals(new String(bytes,StandardCharsets.US_ASCII)))throw new IOException();
                }
                if(closed)return;
                paired=candidate;
                try{persist(raw);}catch(Exception ignored){store.edit().clear().apply();}
                signal("paired",candidate.host);
            }catch(Exception err){signal("error",messageFor(err));}
            finally{done();}
        });
    }
    private synchronized void done(){
        if(running!=null){running.disconnect();running=null;}
        active=false;
    }
    private RandomAccessFile scratch()throws IOException{
        File p=File.createTempFile("transfer-",".tmp",activity.getCacheDir());
        RandomAccessFile f=new RandomAccessFile(p,"rw");
        if(!p.delete()){f.close();throw new IOException();}
        return f;
    }
    private static void drop(RandomAccessFile f){if(f!=null)try{f.close();}catch(IOException ignored){}}
    @JavascriptInterface public synchronized void discard(){if(!active){drop(input);input=null;drop(output);output=null;}}
    @JavascriptInterface public synchronized boolean begin(String profile,int length){
        if(active||closed||paired==null||length<=0||length>MAX||profile==null||
          !profile.matches("auto|portrait|natural|lake|warm|mist|night|blur|cut|detail"))return false;
        discard();
        try{input=scratch();expected=length;mode=profile;return true;}
        catch(IOException err){return false;}
    }
    @JavascriptInterface public synchronized boolean append(String data){
        if(active||input==null||data==null||data.length()>CHUNK*2)return false;
        try{
            byte[] part=Base64.decode(data,Base64.NO_WRAP);
            if(input.length()+part.length>expected)throw new IOException();
            input.write(part);return true;
        }catch(Exception err){discard();return false;}
    }
    @JavascriptInterface public synchronized boolean submit(){
        if(active||closed||paired==null||input==null)return false;
        try{if(input.length()!=expected)return false;input.seek(0);}catch(IOException err){discard();return false;}
        active=true;
        RandomAccessFile photo=input;input=null;
        Target target=paired;
        jobs.execute(()->sendPhoto(target,photo));
        return true;
    }
    private void sendPhoto(Target target,RandomAccessFile photo){
        RandomAccessFile result=null;
        String event="error",message="无法连接，请检查配对状态与网络，原片仍保留";
        try{
            running=target.connect("/v1/edit/"+mode);
            HttpsURLConnection conn=running;
            conn.setRequestMethod("POST");conn.setDoOutput(true);
            conn.setRequestProperty("Content-Type","image/jpeg");
            conn.setFixedLengthStreamingMode(expected);
            byte[] buffer=new byte[65536];
            try(OutputStream out=conn.getOutputStream()){
                int count;
                while((count=photo.read(buffer))!=-1)out.write(buffer,0,count);
            }
            signal("progress","电脑正在精修，请保持两个应用开启…");
            int status=conn.getResponseCode();
            if(status!=200){
                if(status==403)message="配对已失效，请在电脑按 F6 重新配对";
                else if(status==422||status==413){
                    message="照片不符合条件，请检查尺寸或换一张人物清楚的照片";
                    try(InputStream error=conn.getErrorStream()){
                        int count=error.read(buffer,0,100);
                        if(count>0){
                            String issue=new String(buffer,0,count,StandardCharsets.US_ASCII);
                            if(issue.equals("face")||issue.equals("subject"))message="没有定位到清晰人物，请改用自动推荐或风景调色";
                            if(issue.equals("detail_size"))message="两倍放大最多支持 800 万像素，请先裁剪";
                        }
                    }
                }else message="电脑处理失败，请检查设备状态和可用内存";
                return;
            }
            String type=conn.getContentType();
            int length=conn.getContentLength();
            if(!("image/jpeg".equals(type)||"image/png".equals(type))||length<=0||length>64*1024*1024)throw new IOException();
            result=scratch();
            try(InputStream in=conn.getInputStream()){
                int remaining=length;
                while(remaining>0){
                    int n=in.read(buffer,0,Math.min(remaining,buffer.length));
                    if(n<1)throw new EOFException();
                    result.write(buffer,0,n);
                    remaining-=n;
                }
            }
            if(result.length()!=length)throw new IOException();
            result.seek(0);
            synchronized(this){if(closed)return;output=result;result=null;}
            message=type+"|"+length+("1".equals(conn.getHeaderField("X-Luma-Review"))?"|1":"|0");
            event="ready";
        }catch(Exception failure){
            if(failure instanceof javax.net.ssl.SSLProtocolException){
                android.util.Log.w("LumaLink","TLS payload interrupted · "+(result==null?"response": "download")+" · "+failure.getMessage());
                message="传输中断，请检查网络稳定性后重试。";
            }else message=messageFor(failure);
        }
        finally{
            drop(photo);drop(result);
            done();signal(event,message);
        }
    }
    @JavascriptInterface public synchronized String read(){
        if(output==null||active)return "";
        try{
            byte[] buffer=new byte[CHUNK];
            int n=output.read(buffer);
            if(n>0)return Base64.encodeToString(buffer,0,n,Base64.NO_WRAP);
        }catch(IOException ignored){}
        drop(output);output=null;return "";
    }
    synchronized void close(){
        closed=true;
        if(running!=null)running.disconnect();
        drop(input);drop(output);input=output=null;
        jobs.shutdownNow();
    }
}
