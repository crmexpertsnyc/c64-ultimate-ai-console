; RetroPilot on the C64: your list of games, 40 columns, keyboard or joystick in port 2.
; Built by app/library/c64client.py, which puts the list behind the last label.
; It never uses the network. To start a game it leaves a note in the tape buffer ($033C). A console that is
; paired with this copy reads the note and starts the game the way it always does.
.basic
        JMP start

chrout = $FFD2
getin  = $FFE4
to     = $FB            ; screen position
from   = $FD            ; text
box    = $033C          ; the note: "RPLT", version, key (8), state, number (2), game, check

; --- what the console fills in
key       = data
paired    = data+8
startmode = data+9
total     = data+10
recents   = data+11
recent    = data+12
made      = data+32
records   = data+44     ; 96 bytes each: 1 = favorite, title (31), two lines (32 each); every text ends with 0

mode:   .byte 0         ; 0 favorites, 1 recent, 2 all
count:  .byte 0
cur:    .byte 0
top:    .byte 0
item:   .byte 0
row:    .byte 0
rev:    .byte 0
pos:    .byte 0
slen:   .byte 0
stick:  .byte $1F
nonce:  .byte 0, 0
ticks:  .byte 0
old:    .byte 0, 0, 0
lo:     .byte 0
hi:     .byte 0
stext:  .fill 17, 0
view:   .fill 256, 0

start:  LDA $D020
        STA old
        LDA $D021
        STA old+1
        LDA $0286
        STA old+2
        LDA #14
        STA $D020
        LDA #6
        STA $D021
        LDX #4
b1:     LDA magic,X
        STA box,X
        DEX
        BPL b1
        LDX #7
b2:     LDA key,X
        STA box+5,X
        DEX
        BPL b2
        LDA #0
        STA box+13
        LDA startmode
        STA mode
        JSR build

; --- the list
list:   JSR paint
wait:   JSR input
        CMP #1
        BEQ up
        CMP #2
        BEQ down
        CMP #3
        BEQ pgup
        CMP #4
        BEQ pgdn
        CMP #5
        BEQ open
        CMP #7
        BEQ mfav
        CMP #8
        BEQ mrec
        CMP #9
        BEQ mall
        CMP #10
        BNE w1
        JMP search
w1:     CMP #11
        BNE wait
        JMP quit
up:     LDA cur
        BEQ wait
        DEC cur
        JMP list
down:   LDX cur
        INX
        CPX count
        BCS wait
        STX cur
        JMP list
pgup:   LDA cur
        SEC
        SBC #18
        BCS p1
        LDA #0
p1:     STA cur
        JMP list
pgdn:   LDA count
        BEQ wait
        LDA cur
        CLC
        ADC #18
        BCS p2
        CMP count
        BCC p1
p2:     LDX count
        DEX
        STX cur
        JMP list
open:   LDA count
        BEQ wait
        JMP detail
mfav:   LDA #0
        BEQ mset
mrec:   LDA #1
        BNE mset
mall:   LDA #2
mset:   STA mode
        LDA #0
        STA slen
        JSR build
        JMP list

quit:   LDA #147
        JSR chrout
        LDA old
        STA $D020
        LDA old+1
        STA $D021
        LDA old+2
        STA $0286
        LDA #0
        STA box
        STA box+13
        RTS

; --- one game
detail: JSR clear
        LDX cur
        LDA view,X
        STA item
        JSR record
        LDX #3
        JSR at
        JSR say
        LDA #31
        JSR skip
        LDX #6
        JSR at
        JSR say
        LDA #32
        JSR skip
        LDX #8
        JSR at
        JSR say
        LDX #12
        LDA #<tplay
        LDY #>tplay
        JSR line
        LDX #14
        LDA #<tback
        LDY #>tback
        JSR line
d1:     JSR input
        CMP #12
        BEQ play
        CMP #5
        BEQ play
        CMP #6
        BEQ d2
        CMP #3
        BEQ d2
        CMP #11
        BNE d1
        JMP quit
d2:     JMP list

; --- ask the console to start it
play:   LDA paired
        BNE a1
        LDX #18
        LDA #<tnot
        LDY #>tnot
        JSR line
        LDX #19
        LDA #<tnot2
        LDY #>tnot2
        JSR line
        JMP d1
a1:     LDX #18
        LDA #<task
        LDY #>task
        JSR line
        LDX #19
        LDA #<tnone
        LDY #>tnone
        JSR line
        LDX #20
        LDA #<tnone
        LDY #>tnone
        JSR line
        INC nonce
        LDA $A2
        EOR $DC04
        STA nonce+1
        LDA nonce
        STA box+14
        LDA nonce+1
        STA box+15
        LDA item
        STA box+16
        EOR box+14
        EOR box+15
        EOR #$A5
        STA box+17
        LDA #1
        STA box+13
        LDA #0
        STA ticks
        LDA $A1
        STA lo
a2:     JSR input0
        CMP #6
        BEQ a5
        LDA $A1
        CMP lo
        BEQ a2
        STA lo
        INC ticks
        LDA ticks
        CMP #5
        BNE a2
        LDX #18
        LDA #<tno1
        LDY #>tno1
        JSR line
        LDX #19
        LDA #<tno2
        LDY #>tno2
        JSR line
        LDX #20
        LDA #<tno3
        LDY #>tno3
        JSR line
        LDA #0
        STA box+13
        JMP d1
a5:     LDA #0
        STA box+13
        JMP list

; --- search
search: LDA #0
        STA slen
s1:     LDX #21
        LDA #<tfind
        LDY #>tfind
        JSR line
        LDX slen
        LDA #0
        STA stext,X
        LDX #21
        JSR at
        LDA #8
        CLC
        ADC to
        STA to
        BCC s2
        INC to+1
s2:     LDA #<stext
        STA from
        LDA #>stext
        STA from+1
        LDA #$80
        STA rev
        JSR say
        LDA #0
        STA rev
s3:     JSR getin
        BEQ s3
        CMP #13
        BEQ s6
        CMP #20
        BEQ s5
        CMP #32
        BCC s3
        CMP #96
        BCS s3
        LDX slen
        CPX #16
        BEQ s3
        STA stext,X
        INC slen
        JMP s1
s5:     LDA slen
        BEQ s3
        DEC slen
        JMP s1
s6:     LDA #2
        STA mode
        JSR build
        JMP list

; --- which games are in the view
build:  LDA #0
        STA cur
        STA count
        STA pos
        LDA mode
        CMP #1
        BEQ g5
g1:     LDA pos
        CMP total
        BEQ g9
        JSR record
        LDA mode
        BNE g3
        LDA flag
        BEQ g4
g3:     JSR match
        BCC g4
        LDX count
        LDA pos
        STA view,X
        INC count
g4:     INC pos
        JMP g1
g5:     LDX pos
        CPX recents
        BEQ g9
        LDA recent,X
        STA view,X
        INC pos
        INC count
        JMP g5
g9:     RTS

; carry set: the title holds the text that was typed
match:  LDA slen
        BEQ yes
        LDA #0
        STA lo
m1:     LDY lo
        LDA (from),Y
        BEQ no
        LDX #0
m2:     CPX slen
        BEQ yes
        LDA (from),Y
        BEQ no
        CMP stext,X
        BNE m3
        INY
        INX
        BNE m2
m3:     INC lo
        BNE m1
yes:    SEC
        RTS
no:     CLC
        RTS

; A = number of a game: "from" points to its title, "flag" is set for a favorite. number * 96 = number * 32 * 3
record: STA lo
        LDA #0
        STA hi
        LDX #5
r1:     ASL lo
        ROL hi
        DEX
        BNE r1
        LDA #<records
        STA from
        LDA #>records
        STA from+1
        LDX #3
r2:     LDA from
        CLC
        ADC lo
        STA from
        LDA from+1
        ADC hi
        STA from+1
        DEX
        BNE r2
        LDY #0
        LDA (from),Y
        STA flag
        LDA #1
skip:   CLC
        ADC from
        STA from
        BCC r3
        INC from+1
r3:     RTS
flag:   .byte 0

; --- the screen
paint:  JSR clear
        LDX #0
        JSR at
        LDX mode
        LDA tlo,X
        STA from
        LDA thi,X
        STA from+1
        JSR say
        LDX #1
        LDA #<made
        LDY #>made
        JSR line
        LDA count
        BNE n1
        LDX #5
        LDA #<tempty
        LDY #>tempty
        JSR line
n1:     LDA cur
        LDX #0
n2:     CMP #18
        BCC n3
        SBC #18
        PHA
        TXA
        CLC
        ADC #18
        TAX
        PLA
        JMP n2
n3:     STX top
        LDA #0
        STA row
n4:     LDA top
        CMP count
        BCS n6
        LDA row
        CMP #18
        BCS n6
        LDX top
        LDA view,X
        JSR record
        LDA top
        CMP cur
        BNE n5
        LDA #$80
        STA rev
n5:     LDA row
        CLC
        ADC #3
        TAX
        JSR at
        JSR say
        LDA #0
        STA rev
        INC top
        INC row
        JMP n4
n6:     LDX #22
        LDA #<th1
        LDY #>th1
        JSR line
        LDX #23
        LDA #<th2
        LDY #>th2
        JSR line
        LDX #24
        LDA #<th3
        LDY #>th3

; X = row, A and Y = text
line:   STA from
        STY from+1
        JSR at

; writes "from" at "to"
say:    LDY #0
y1:     LDA (from),Y
        BEQ y2
        AND #$3F
        ORA rev
        STA (to),Y
        INY
        CPY #38
        BNE y1
y2:     RTS

; X = row: "to" is its second column
at:     LDA #1
        STA to
        LDA #4
        STA to+1
        CPX #0
        BEQ t2
t1:     LDA to
        CLC
        ADC #40
        STA to
        BCC t3
        INC to+1
t3:     DEX
        BNE t1
t2:     RTS

clear:  LDA #1
        STA $0286
        LDA #147
        JSR chrout
        RTS

; --- keyboard and joystick: A = what to do
input:  JSR input0
        CMP #0
        BEQ input
        RTS
input0: JSR getin
        BEQ i3
        LDX #0
i1:     CMP keys,X
        BEQ i2
        INX
        CPX #18
        BNE i1
        LDA #0
        RTS
i2:     LDA acts,X
        RTS
i3:     LDA $DC00
        AND #$1F
        CMP stick
        BEQ i5
        STA stick
        EOR #$1F
        LDX #0
i4:     LSR A
        BCS i6
        INX
        CPX #5
        BNE i4
i5:     LDA #0
        RTS
i6:     INX
        TXA
        RTS

keys:   .byte 145, 17, 157, 29, 13, 32, 20, 95, 133, 134, 135, 136, 81, 3, 80, 70, 82, 65
acts:   .byte 1, 2, 3, 4, 5, 5, 6, 6, 7, 8, 9, 10, 11, 11, 12, 7, 8, 9
magic:  .text "RPLT"
        .byte 1
tlo:    .byte <tfav, <trec, <tall
thi:    .byte >tfav, >trec, >tall
tfav:   .text "RETROPILOT              YOUR FAVORITES"
        .byte 0
trec:   .text "RETROPILOT             PLAYED RECENTLY"
        .byte 0
tall:   .text "RETROPILOT                   ALL GAMES"
        .byte 0
tempty: .text "NOTHING HERE. TRY F5 FOR ALL GAMES."
        .byte 0
th1:    .text "UP DOWN: CHOOSE   LEFT RIGHT: PAGE"
        .byte 0
th2:    .text "F1 FAVORITES  F3 RECENT  F5 ALL"
        .byte 0
th3:    .text "F7 SEARCH  RETURN OR FIRE: OPEN  Q END"
        .byte 0
tplay:  .text "RETURN OR FIRE: PLAY"
        .byte 0
tback:  .text "DEL OR LEFT: BACK     Q: BACK TO BASIC"
        .byte 0
tfind:  .text "SEARCH:                  RETURN: FIND"
        .byte 0
tnot:   .text "THIS COPY IS ONLY FOR LOOKING."
        .byte 0
tnot2:  .text "START THE GAME FROM THE CONSOLE.      "
        .byte 0
task:   .text "ASKING THE CONSOLE...                 "
        .byte 0
tnone:  .text "                                      "
        .byte 0
tno1:   .text "NO ANSWER. THE CONSOLE IS OFF, OR IT  "
        .byte 0
tno2:   .text "IS NOT WAITING, OR THIS COPY MAY NO   "
        .byte 0
tno3:   .text "LONGER ASK. LOOK UNDER DEVICES THERE. "
        .byte 0
data:
