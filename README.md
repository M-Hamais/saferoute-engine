# 🚑 SafeRoute — Emergency Route Intelligence Engine

**SafeRoute** is a live emergency navigation and routing web app designed for responders like ambulances, police, and fire services. Instead of blindly picking the shortest road, SafeRoute factors in **active road incidents, closures, and delay penalties** to find the safest and fastest route in real time.

> Built for **CloudForge AI Hackathon '26** — *AWS Student Builder Group, UET Lahore*

---

## 🌐 Live Links

* **🚀 Live Web App (Interactive Map):** [https://saferoute-engine.vercel.app/map](https://saferoute-engine.vercel.app/map)
* **⚙️ Interactive API Docs (Swagger):** [https://saferoute-engine.vercel.app/docs](https://saferoute-engine.vercel.app/docs)
* **💻 GitHub Repository:** [https://github.com/M-Hamais/saferoute-engine](https://github.com/M-Hamais/saferoute-engine)

---

## ✨ How SafeRoute Works (User Walkthrough)

No coding knowledge is needed to use SafeRoute—just open the live map link and follow these steps:

### 1. Plan Your Route
* **Choose Start (`From`) & Destination (`To`):** Type or select intersections across Lahore (e.g., *Gate-4 Road junction* to *Sultan Ahmed Road*), use your current location, or swap points in one click.
* **Quick-Find Emergency Services:** Quickly locate nearby emergency hubs (**Rescue 1122 · Police 15 · Fire 16**) right from the top bar.
* **Select Vehicle Profile:** Choose your responder type (such as **Ambulance**) and optional time constraints, then click **Get directions**.

### 2. Live Incident Avoidance & Rerouting
* **Visual Hazard Markers:** Active road incidents and obstructions appear directly on the map (`!` warning icons) and in the **Active incidents** counter on the left sidebar.
* **Report an Incident:** Anyone can expand the **Report an incident** panel on the left to log a new roadblock or delay, immediately updating route calculations around the affected area.

### 3. Route Comparison & Turn-by-Turn Insights
Once a route is calculated, SafeRoute displays:
* **Fastest vs. Alternative Routes:** Compare the **Fastest** route against **Alt 1** and **Alt 2** with estimated travel time, distance, and **detour factor**.
* **Arrival & Trip Breakdown:** View estimated arrival time, nearby intersections (like *City Hospital*), step-by-step directions, and a live countdown mode.

---

## 🧠 Behind the Scenes (In Simple Terms)

1. **Road Network Graph:** City intersections are modeled as **nodes** connected by **road segments (edges)** with real distances and travel times.
2. **Incident-Weighted Cost:** Every road is evaluated using:
   $$\text{Route Cost} = \text{Base Travel Time / Distance} + \text{Incident Penalty}$$
3. **Dynamic Shortest-Path Engine:** Using **Dijkstra's Algorithm**, SafeRoute automatically steers emergency vehicles away from blocked or heavily penalized roads.

---

## 💻 Run Locally on Your Computer (Optional)

If you want to run SafeRoute locally instead of using the live Vercel link:

1. **Download or Clone the Repository:**
   ```bash
   git clone https://github.com/M-Hamais/saferoute-engine.git
   cd saferoute-engine
   ```
2. **Install Dependencies:**
   ```bash
   pip install -r requirements.txt
   ```
3. **Start the App:**
   ```bash
   uvicorn main:app --reload
   ```
4. Open **[http://127.0.0.1:8000/map](http://127.0.0.1:8000/map)** in your browser.

---

## 🧪 Quick API Examples (cURL)

Judges and developers can also test the backend API directly:

```bash
# 1. Request an emergency route
curl -X POST "https://saferoute-engine.vercel.app/route" \
  -H "Content-Type: application/json" \
  -d '{"origin": "Gate-4 Road junction", "destination": "Sultan Ahmed Road", "vehicle": "Ambulance"}'

# 2. Check active incidents
curl -X GET "https://saferoute-engine.vercel.app/incidents"
```

---

Note: currently limited to 15x15 Km of area around the user within the lahore.

## 👥 Team
Built by **Team SafeRoute** — First-Year AI Engineering Students, **UET Lahore**.