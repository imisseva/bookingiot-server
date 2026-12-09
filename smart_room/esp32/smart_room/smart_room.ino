#include <Arduino.h>
#include <ArduinoJson.h>
#include <DHT.h>
#include <esp_system.h>

// ESP32 classic WROOM-32, Arduino-ESP32 3.x. USB-UART on Serial (GPIO1/3).
#define SERVO_PIN 23
#define IR1_PIN 18
#define IR2_PIN 19
#define FAN_A1_PIN 25
#define FAN_A2_PIN 26
#define LIGHT_B1_PIN 27
#define LIGHT_B2_PIN 14
#define DHT_PIN 4
#define FLAME_PIN 32
#define IR_ACTIVE_LOW true
#define FLAME_ACTIVE_LOW true
#define DUTY_CLOSED 4915
#define DUTY_OPEN 1638
#define IR_DEBOUNCE_MS 100UL
#define EXIT_HOLD_MS 1500UL
#define CLOSE_DELAY_MS 2000UL
#define ENTRY_TIMEOUT_MS 15000UL
#define IR_PRINT_MS 10000UL
#define DHT_READ_MS 30000UL
#define FLAME_CONFIRM_MS 200UL
#define FLAME_RESET_MS 300UL

DHT dht(DHT_PIN, DHT11);
struct DebouncedIR { uint8_t pin; bool stableState; bool lastRawState; unsigned long lastChangeTime; };
DebouncedIR ir1Sensor={IR1_PIN,false,false,0}, ir2Sensor={IR2_PIN,false,false,0};
enum DoorState { STATE_CLOSED, STATE_ENTER_WAIT_IR1, STATE_ENTER_WAIT_IR2,
  STATE_ENTER_WAIT_CLEAR, STATE_EXIT_WAIT_OUT, STATE_CLOSING_DELAY };
DoorState currentState=STATE_CLOSED;
unsigned long stateTimer=0, ir2HoldStart=0, lastIrPrintTimer=0, lastDhtTimer=0;
unsigned long flameStartTime=0,lastFireSeen=0, entryStart=0;
bool isFireConfirmed=false, dhtValid=false;
float tempC=NAN, humidity=NAN;
int peopleCount=0, fanLevel=0, lightLevel=0;
String sessionId="", serialBuffer="";
uint32_t bootId=0;

void emit(JsonDocument &d){ serializeJson(d,Serial); Serial.println(); }
void logLine(const String &line){ Serial.println("[ESP32] " + line); }
bool rawIR(int pin){return IR_ACTIVE_LOW ? digitalRead(pin)==LOW : digitalRead(pin)==HIGH;}
bool updateIR(DebouncedIR &ir){
  bool raw=rawIR(ir.pin);
  if(raw!=ir.lastRawState){ir.lastRawState=raw;ir.lastChangeTime=millis();}
  if(millis()-ir.lastChangeTime>=IR_DEBOUNCE_MS) ir.stableState=raw;
  return ir.stableState;
}
void reportState(const char* source="esp32"){
  JsonDocument d; d["type"]="state"; d["source"]=source;
  d["fan"]=fanLevel;d["light"]=lightLevel;emit(d);
}
void reportSensors(){
  JsonDocument d;d["type"]="sensors";d["fire_detected"]=isFireConfirmed;
  d["temperature_valid"]=dhtValid;
  if(dhtValid){d["temperature_c"]=tempC;d["humidity"]=humidity;}
  emit(d);
}
void result(const String &id,const char *device,bool ok,int value=0,const char *reason=nullptr){
  JsonDocument d;d["type"]="command_result";d["id"]=id;d["device"]=device;
  d["ok"]=ok;if(ok)d["value"]=value;else d["reason"]=reason?reason:"rejected";emit(d);
}
void openDoor(){ledcWrite(SERVO_PIN,DUTY_OPEN);logLine("CUA MO");}
void closeDoor(){ledcWrite(SERVO_PIN,DUTY_CLOSED);logLine("CUA DONG");}
void setFanSpeed(int level){
  fanLevel=constrain(level,0,100);
  float pct=fanLevel==0?0.0f:25.0f+(fanLevel-1)*50.0f/99.0f;
  ledcWrite(FAN_A1_PIN,(uint32_t)roundf(pct*255.0f/100.0f));
  logLine("QUAT: "+String(fanLevel)+"% (PWM "+String(pct,1)+"%)");
}
void setLightLevel(int level){
  lightLevel=constrain(level,0,100);
  ledcWrite(LIGHT_B1_PIN,(uint32_t)roundf(lightLevel*255.0f/100.0f));
  logLine("DEN: "+String(lightLevel)+"%");
}
void passage(const char *kind){
  JsonDocument d;d["type"]=kind;d["people"]=peopleCount;
  if(strcmp(kind,"entry_confirmed")==0)d["session_id"]=sessionId;
  emit(d);
  JsonDocument c;c["type"]="people";c["count"]=peopleCount;emit(c);
}
void handleCommand(const String &line){
  JsonDocument d;
  if(deserializeJson(d,line)){logLine("INVALID JSON");return;}
  String cmd=d["cmd"] | "";String id=d["id"] | "";
  String source=d["source"] | "system";
  if(cmd=="heartbeat"){
    JsonDocument r;r["type"]="heartbeat";r["id"]=id;r["boot_id"]=bootId;emit(r);return;
  }
  if(cmd=="get_state"){reportState(source.c_str());return;}
  if(cmd=="get_sensors"){reportSensors();return;}
  if(cmd=="set_fan"||cmd=="set_light"){
    if(!d["value"].is<int>() || d["value"].as<int>()<0 || d["value"].as<int>()>100){
      result(id,cmd=="set_fan"?"fan":"light",false,0,"invalid_value");return;
    }
    int v=d["value"].as<int>();
    if(cmd=="set_fan")setFanSpeed(v);else setLightLevel(v);
    result(id,cmd=="set_fan"?"fan":"light",true,v);reportState(source.c_str());return;
  }
  if(cmd=="open_door"){
    if(currentState!=STATE_CLOSED){result(id,"door",false,0,"door_busy");return;}
    sessionId=id;openDoor();entryStart=millis();ir2HoldStart=0;
    currentState=STATE_ENTER_WAIT_IR1;result(id,"door",true,1);return;
  }
  if(cmd=="lock_door"){
    if(currentState==STATE_CLOSED){closeDoor();result(id,"door",true,0);}
    else result(id,"door",false,0,"passage_active");return;
  }
  if(cmd=="restart"){
    result(id,"system",true,1);Serial.flush();delay(100);ESP.restart();return;
  }
  result(id,"system",false,0,"unknown_command");
}
void readSerial(){
  while(Serial.available()){
    char c=(char)Serial.read();
    if(c=='\n'||c=='\r'){
      if(serialBuffer.length()){handleCommand(serialBuffer);serialBuffer="";}
    }else if(serialBuffer.length()<512)serialBuffer+=c;
    else serialBuffer="";
  }
}
void checkEnvironment(){
  unsigned long now=millis();
  bool fireRaw=FLAME_ACTIVE_LOW?digitalRead(FLAME_PIN)==LOW:digitalRead(FLAME_PIN)==HIGH;
  if(fireRaw){
    lastFireSeen=now;
    if(!flameStartTime)flameStartTime=now;
    else if(now-flameStartTime>=FLAME_CONFIRM_MS&&!isFireConfirmed){
      isFireConfirmed=true;reportSensors();logLine("CANH BAO CHAY");
    }
  }else if(now-lastFireSeen>=FLAME_RESET_MS){
    if(isFireConfirmed){isFireConfirmed=false;reportSensors();logLine("HET CHAY");}
    flameStartTime=0;
  }
  if(now-lastDhtTimer>=DHT_READ_MS){
    lastDhtTimer=now;
    float h=dht.readHumidity(),t=dht.readTemperature();
    dhtValid=!isnan(h)&&!isnan(t);
    if(dhtValid){humidity=h;tempC=t;reportSensors();}
    else logLine("DHT11 READ ERROR");
  }
}
void setup(){
  Serial.begin(115200);
  pinMode(IR1_PIN,INPUT);pinMode(IR2_PIN,INPUT);pinMode(FLAME_PIN,INPUT_PULLUP);
  ir1Sensor.lastRawState=ir1Sensor.stableState=rawIR(IR1_PIN);
  ir2Sensor.lastRawState=ir2Sensor.stableState=rawIR(IR2_PIN);
  ledcAttach(SERVO_PIN,50,16);closeDoor();
  pinMode(FAN_A2_PIN,OUTPUT);digitalWrite(FAN_A2_PIN,LOW);
  ledcAttach(FAN_A1_PIN,5000,8);setFanSpeed(0);
  pinMode(LIGHT_B2_PIN,OUTPUT);digitalWrite(LIGHT_B2_PIN,LOW);
  ledcAttach(LIGHT_B1_PIN,5000,8);setLightLevel(0);
  dht.begin();bootId=esp_random();
  JsonDocument d;d["type"]="boot";d["boot_id"]=bootId;emit(d);
  reportState("boot");reportSensors();logLine("READY");
}
void loop(){
  readSerial();checkEnvironment();
  bool ir1=updateIR(ir1Sensor),ir2=updateIR(ir2Sensor);
  unsigned long now=millis();
  if(now-lastIrPrintTimer>=IR_PRINT_MS){
    lastIrPrintTimer=now;
    logLine("IR1="+String(ir1)+" IR2="+String(ir2)+" FIRE="+String(isFireConfirmed));
  }
  switch(currentState){
    case STATE_CLOSED:
      if(ir2){
        if(!ir2HoldStart){ir2HoldStart=now;logLine("RA: IR2 active, waiting 1500ms");}
        else if(now-ir2HoldStart>=EXIT_HOLD_MS){openDoor();ir2HoldStart=0;currentState=STATE_EXIT_WAIT_OUT;}
      }else ir2HoldStart=0;
      break;
    case STATE_ENTER_WAIT_IR1:
      if(ir1){logLine("VAO: IR1 detected");currentState=STATE_ENTER_WAIT_IR2;}
      else if(now-entryStart>=ENTRY_TIMEOUT_MS&&!ir1&&!ir2){
        logLine("VAO: timeout 15s");closeDoor();sessionId="";currentState=STATE_CLOSED;
      }
      break;
    case STATE_ENTER_WAIT_IR2:
      if(ir2){peopleCount++;passage("entry_confirmed");logLine("VAO: IR2 detected");currentState=STATE_ENTER_WAIT_CLEAR;}
      break;
    case STATE_ENTER_WAIT_CLEAR:
      if(!ir2){stateTimer=now;currentState=STATE_CLOSING_DELAY;}
      break;
    case STATE_EXIT_WAIT_OUT:
      if(ir1&&!ir2){if(peopleCount>0)peopleCount--;passage("exit_confirmed");stateTimer=now;currentState=STATE_CLOSING_DELAY;}
      break;
    case STATE_CLOSING_DELAY:
      // Reset quiet timer while either IR is active; require 2 seconds of clear passage.
      if(ir1||ir2)stateTimer=now;
      else if(now-stateTimer>=CLOSE_DELAY_MS){closeDoor();sessionId="";currentState=STATE_CLOSED;}
      break;
  }
}
