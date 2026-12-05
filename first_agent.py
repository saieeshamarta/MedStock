from uagents import Agent, Context

medstock = Agent(
    name="MedStock",
    seed="YOUR_UNIQUE_PRIVATE_SEED",
    port=8001,
    endpoint=("http://127.0.0.1:8001/submit"),
    mailbox=True,
)

@medstock.on_event("startup")
async def startup(ctx: Context):
    ctx.logger.info("MedStock mailbox agent is running!")

if __name__ == "__main__":
    medstock.run()