import streamlit as st
import requests
import pandas as pd
from datetime import datetime, timezone
import time
import queue
import threading
import os
from dotenv import load_dotenv
import json
import plotly.express as px
import numpy as np
from sklearn.linear_model import LinearRegression

load_dotenv()

ETHERSCAN_API_KEY = os.getenv('ETHERSCAN_API_KEY')
GROK_API_KEY = os.getenv('GROK_API_KEY')
BEACON_DEPOSIT_CONTRACT = '0x00000000219ab540356cbb839cbe05303d7705fa'

class Agent:
    def __init__(self, input_queue=None, output_queue=None):
        self.input_queue = input_queue
        self.output_queue = output_queue

    def run(self):
        pass

class DataRetrievalAgent(Agent):
    def __init__(self, wallet_address, output_queue):
        super().__init__(output_queue=output_queue)
        self.wallet_address = wallet_address

    def fetch_rewards(self):
        url = f"https://api.etherscan.io/api?module=account&action=txlistinternal&address={self.wallet_address}&startblock=0&endblock=99999999&sort=asc&apikey={ETHERSCAN_API_KEY}"
        response = requests.get(url)
        if response.status_code != 200:
            raise Exception("Etherscan API error")
        data = response.json()['result']
        
        rewards = []
        start_ts = int(datetime(2025, 1, 1, tzinfo=timezone.utc).timestamp())
        end_ts = int(datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp())
        for tx in data:
            ts = int(tx['timeStamp'])
            if start_ts <= ts < end_ts and float(tx['value']) > 0:
                eth_amount = float(tx['value']) / 10**18
                rewards.append((ts, eth_amount))
        return rewards

    def run(self):
        try:
            rewards = self.fetch_rewards()
            self.output_queue.put(rewards)
        except Exception as e:
            self.output_queue.put(e)

class PriceCalculationAgent(Agent):
    def run(self):
        try:
            rewards = self.input_queue.get()
            enriched = []
            for ts, eth in rewards:
                date = datetime.fromtimestamp(ts).strftime('%d-%m-%Y')
                url = f"https://api.coingecko.com/api/v3/coins/ethereum/history?date={date}&localization=false"
                response = requests.get(url)
                if response.status_code != 200:
                    time.sleep(1)
                    continue
                price = response.json()['market_data']['current_price']['usd']
                usd_value = eth * price
                enriched.append((ts, eth, price, usd_value))
                time.sleep(0.5)
            self.output_queue.put(enriched)
        except Exception as e:
            self.output_queue.put(e)

class ReportGeneratorAgent(Agent):
    def __init__(self, input_queue, output_queue):
        super().__init__(input_queue=input_queue, output_queue=output_queue)

    def run(self):
        try:
            data = self.input_queue.get()
            if isinstance(data, Exception):
                raise data
            df = pd.DataFrame(data, columns=['Timestamp', 'ETH Amount', 'ETH Price (USD)', 'USD Value'])
            df['Date'] = pd.to_datetime(df['Timestamp'], unit='s')
            total_income = df['USD Value'].sum()
            # Pass data to AI agent
            report_data = {
                'total_income_usd': total_income,
                'rewards': df[['Date', 'ETH Amount', 'USD Value']].to_dict('records')
            }
            self.output_queue.put((df, report_data))
        except Exception as e:
            self.output_queue.put(e)

class AIInsightsAgent(Agent):
    def __init__(self, input_queue):
        super().__init__(input_queue=input_queue)

    def call_grok(self, prompt):
        if not GROK_API_KEY:
            raise Exception("Grok API key not found.")
        
        url = "https://api.x.ai/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {GROK_API_KEY}",
            "Content-Type": "application/json"
        }
        payload = {
            "model": "grok-beta",
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.5,
            "max_tokens": 500
        }
        response = requests.post(url, headers=headers, json=payload)
        if response.status_code != 200:
            raise Exception(f"Grok API error: {response.text}")
        return response.json()['choices'][0]['message']['content']

    def generate_summary(self, data):
        prompt = (
            "Summarize this 2025 Ethereum staking income data in a concise, "
            "factual report for tax filing purposes. Include total USD income and key highlights. "
            "Do not provide any tax advice. Data: "
            f"{json.dumps(data)}"
        )
        return self.call_grok(prompt)

    def detect_anomalies(self, data):
        prompt = (
            "Analyze this 2025 Ethereum staking income data for any anomalies, such as unusually high or low rewards, "
            "irregular timing, or patterns that deviate from typical staking behavior. Provide factual observations only. "
            "Data: "
            f"{json.dumps(data)}"
        )
        return self.call_grok(prompt)

    def explain_taxes(self):
        prompt = (
            "Provide a general, factual explanation of how Ethereum staking rewards are typically treated for US tax purposes "
            "based on public IRS guidelines as of 2025. Explain concepts like ordinary income at fair market value. "
            "Emphasize that this is not personalized tax advice and users should consult a professional."
        )
        return self.call_grok(prompt)

    def predict_future(self, data):
        prompt = (
            "Based on this 2025 Ethereum staking income data, provide a factual prediction for future staking rewards in 2026. "
            "Consider historical patterns, average daily/weekly rewards, and general Ethereum network trends. "
            "Do not provide financial advice. Use simple extrapolation if needed. Data: "
            f"{json.dumps(data)}"
        )
        return self.call_grok(prompt)

    def answer_question(self, question, data):
        prompt = (
            "Answer this question about the 2025 Ethereum staking income data or general staking concepts factually: "
            f"'{question}'. Use the provided data where relevant: {json.dumps(data)}. "
            "Do not provide tax advice."
        )
        return self.call_grok(prompt)

    def run(self):
        try:
            df, report_data = self.input_queue.get()
            if isinstance(report_data, Exception):
                raise report_data
            
            insights = {}
            insights['summary'] = self.generate_summary(report_data)
            insights['anomalies'] = self.detect_anomalies(report_data)
            insights['tax_explain'] = self.explain_taxes()
            insights['future_pred'] = self.predict_future(report_data)
            
            self.output_queue.put((df, insights))  # Assuming we add an output_queue for Streamlit
        except Exception as e:
            self.output_queue.put(e)

def run_agents(wallet_address):
    price_queue = queue.Queue()
    report_queue = queue.Queue()
    ai_queue = queue.Queue()
    final_queue = queue.Queue()

    retrieval_agent = DataRetrievalAgent(wallet_address, price_queue)
    price_agent = PriceCalculationAgent(input_queue=price_queue, output_queue=report_queue)
    report_agent = ReportGeneratorAgent(input_queue=report_queue, output_queue=ai_queue)
    ai_agent = AIInsightsAgent(input_queue=ai_queue)
    ai_agent.output_queue = final_queue  # Add output for final results

    threads = [
        threading.Thread(target=retrieval_agent.run),
        threading.Thread(target=price_agent.run),
        threading.Thread(target=report_agent.run),
        threading.Thread(target=ai_agent.run)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    
    result = final_queue.get()
    if isinstance(result, Exception):
        raise result
    return result

# Streamlit App
st.title("Ethereum Staking Income Tracker - 2025")

wallet_address = st.text_input("Enter your Ethereum Wallet Address:", value="YOUR_ETHEREUM_WALLET_ADDRESS_HERE")

if st.button("Generate Report"):
    with st.spinner("Processing..."):
        try:
            df, insights = run_agents(wallet_address)
            st.session_state.df = df
            st.session_state.insights = insights
            df.to_csv('staking_income_2025.csv', index=False)
        except Exception as e:
            st.error(f"Error: {e}")

if 'df' in st.session_state:
    df = st.session_state.df
    insights = st.session_state.insights

    # Display Results
    st.subheader("Staking Income Data")
    st.dataframe(df)

    # Download CSV
    st.download_button("Download CSV", data=df.to_csv(index=False), file_name="staking_income_2025.csv")

    # Analytics
    st.subheader("Helpful Analytics")
    if not df.empty:
        # Line chart of USD Value over time
        fig_line = px.line(df, x='Date', y='USD Value', title='USD Income Over Time')
        st.plotly_chart(fig_line)

        # Bar chart of monthly totals
        df['Month'] = df['Date'].dt.to_period('M')
        monthly = df.groupby('Month')['USD Value'].sum().reset_index()
        monthly['Month'] = monthly['Month'].astype(str)
        fig_bar = px.bar(monthly, x='Month', y='USD Value', title='Monthly Staking Income')
        st.plotly_chart(fig_bar)

        # Stats
        avg_reward = df['ETH Amount'].mean()
        total_eth = df['ETH Amount'].sum()
        st.write(f"Average Reward per Event: {avg_reward:.4f} ETH")
        st.write(f"Total ETH Earned: {total_eth:.4f} ETH")
        st.write(f"Total USD Income: ${df['USD Value'].sum():.2f}")

    # AI Insights
    st.subheader("AI-Generated Summary")
    st.write(insights['summary'])

    st.subheader("AI-Detected Anomalies")
    st.write(insights['anomalies'])

    st.subheader("General Tax Explanations")
    st.write(insights['tax_explain'])

    # Future Predictions
    st.subheader("AI-Predicted Future Staking (2026)")
    st.write(insights['future_pred'])

    # Simple local prediction as backup
    if not df.empty:
        st.subheader("Local Linear Regression Prediction")
        df_sorted = df.sort_values('Date')
        df_sorted['Days'] = (df_sorted['Date'] - df_sorted['Date'].min()).dt.days
        X = df_sorted['Days'].values.reshape(-1, 1)
        y = df_sorted['USD Value'].cumsum()
        model = LinearRegression().fit(X, y)
        future_days = np.array([365])  # Predict cumulative at end of 2025 +1 year
        pred = model.predict(future_days.reshape(-1, 1))[0]
        st.write(f"Predicted Cumulative USD Income by End of 2026 (Simple Linear): ${pred:.2f}")

    # Interactive QA
    st.subheader("Ask Questions about Your Data")
    question = st.text_input("Your Question:")
    if st.button("Ask Grok"):
        if question and 'insights' in st.session_state:
            try:
                ai_agent = AIInsightsAgent(None)  # Temp instance
                answer = ai_agent.answer_question(question, st.session_state.insights)  # Pass insights or report_data
                st.write("AI Answer:")
                st.write(answer)
            except Exception as e:
                st.error(f"QA Error: {e}")

# Recommended, run in a local python virtual env: 
#   pyenv local 3.12.3
#   python -m venv venv
#   source venv/bin/activate
# Install dependencies: pip install -r requirements.txt
# Run with: streamlit run app.py