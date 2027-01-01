Speed test: can the scanner calculate the way with HDMapping's step 1 itself?

The calculation gets an invented cave, whose true way is known. The lidar is not used, no recording is made or read,
nothing is installed or changed, and nothing leaves the scanner. The live view and the recorder stay as they are.

    tar xzf scanner-speed-arm64.tar.gz
    cd scanner-speed-arm64
    sh run.sh          5 to 10 minutes for the speed, then 30 minutes at the pace of a recording, for the heat
    sh run.sh 0        only the speed

Do not record meanwhile. If a recording begins, the test ends itself within some seconds; also at 80 degrees.
Over a connection that may break, start it so that it goes on:

    nohup sh run.sh > output.txt 2>&1 &

Results: report-DATE.txt, and report-DATE.csv with the temperature every 5 seconds.

How to read a line of the report
    times real time      2.0: a minute of recording takes half a minute. Below 1 the calculation falls behind
    by processor time    the same, without waiting for other programs. 2.0 is half of one processor core
    off by               distance from the true way
    large chamber        the hardest case, walls 24 m away
    real speed           the long part, at the pace of a recording, with the preset "balanced"
    throttled            0x0 is good. Anything else: too hot or too little voltage since the start of the scanner

To remove it, delete the folder.
