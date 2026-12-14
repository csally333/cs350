# CS 350 – Emerging Systems Architectures and Technologies

This portfolio contains two projects from my computer science coursework at Southern New Hampshire University.

## Selected artifacts

| Project | Source code | Supporting documentation |
| --- | --- | --- |
| Milestone Three: Morse Code Controller | [Milestone3.py](milestone-three/Milestone3.py) | [State machine](milestone-three/CS350_Milestone_Three_State_Machine.pdf) · [Software tests](milestone-three/Test_Results.txt) |
| Final Project: Smart Thermostat | [Thermostat.py](final-project/Thermostat.py) | [State machine](final-project/CS350_Final_State_Machine.pdf) · [Architecture report](final-project/CS350_Final_Report.docx) · [Software tests](final-project/Test_Results.txt) |

## Course reflection

### Summarize the project and what problem it was solving.
The final project was a prototype for a smart thermostat that could monitor room temperature, adjust a temperature setpoint, and indicate heating or cooling through LEDs. The design also displays information on a 16x2 LCD and sends temperature and mode data through UART to represent communication with a server. Milestone Three was a smaller project that used a state machine, LEDs, and button input to communicate Morse code messages. Both projects demonstrate how software can interact with embedded hardware.

### What did you do particularly well?
I think the organization of the state machines and the approach to testing were strengths of these projects. Separating the state transitions from the hardware interfaces made it possible to test the logic in smaller sections. The software tests verified the Morse code timing, message switching, thermostat modes, temperature adjustments, and display formatting.

### Where could you improve?
I would like to gain more hands-on experience with physical embedded hardware, particularly troubleshooting wiring, sensor communication, and GPIO timing. The projects were tested in software because I did not have access to the course hardware kit. Physical testing is still needed to verify the hardware interfaces. I would also like to expand the thermostat by adding secure Wi-Fi communication and testing how it handles network failures.

### What tools and/or resources are you adding to your support network?
I plan to continue using the Raspberry Pi, GPIO Zero, and Adafruit documentation, along with Python testing tools, GitHub, and draw.io. These resources will help me troubleshoot embedded software, document system behavior, and understand hardware requirements when working on future projects.

### What skills from this project will be particularly transferable to other projects and/or course work?
State machine design, event-driven programming, debugging, and separating software logic from hardware-specific code are skills I can apply to future software development projects. Comparing hardware architectures based on memory, connectivity, peripheral support, and cost also helped me better understand how to make technical decisions based on business requirements.

### How did you make this project maintainable, readable, and adaptable?
The code uses descriptive names, comments, separate functions and classes, and configurable hardware settings. State machine diagrams document the expected behavior, while software tests make it easier to verify the logic after changes. Keeping the hardware interfaces separate from the core logic makes it easier to adapt the projects to different environments in the future.

## Running the software tests

Python 3.10 or later is recommended. The software tests require no physical Raspberry Pi or third-party packages.

```bash
python milestone-three/Milestone3.py --test
python final-project/Thermostat.py --test
```

Both scripts also support `--simulate` and `--hardware` modes. Hardware modes require the appropriate GPIO and peripheral libraries, and the pin assignments and serial configuration must be checked against the actual circuit and lab requirements. The thermostat is an indicator-LED prototype, not a controller for mains-powered HVAC equipment. The software tests do not establish physical hardware operation.
