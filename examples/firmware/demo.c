/*
 * Bare-metal STM32F103C8T6 firmware for the replay example.
 * USART1 command 0x55 changes TIM2 channel 1 duty and sends a one-byte reply.
 * Build the same source with different DEMO_DUTY and DEMO_REPLY values.
 */
#include <stdint.h>

#define REG32(address) (*(volatile uint32_t *)(uintptr_t)(address))
#define BIT(n) (1u << (n))

#define FLASH_ACR REG32(0x40022000)
#define RCC_CR REG32(0x40021000)
#define RCC_CFGR REG32(0x40021004)
#define RCC_APB2ENR REG32(0x40021018)
#define RCC_APB1ENR REG32(0x4002101C)
#define GPIOA_CRL REG32(0x40010800)
#define GPIOA_CRH REG32(0x40010804)
#define GPIOB_CRL REG32(0x40010C00)
#define GPIOB_BSRR REG32(0x40010C10)
#define USART1_SR REG32(0x40013800)
#define USART1_DR REG32(0x40013804)
#define USART1_BRR REG32(0x40013808)
#define USART1_CR1 REG32(0x4001380C)
#define TIM2_CR1 REG32(0x40000000)
#define TIM2_EGR REG32(0x40000014)
#define TIM2_CCMR1 REG32(0x40000018)
#define TIM2_CCER REG32(0x40000020)
#define TIM2_PSC REG32(0x40000028)
#define TIM2_ARR REG32(0x4000002C)
#define TIM2_CCR1 REG32(0x40000034)

extern uint32_t _stack_top;

void reset_handler(void);
static void fault_handler(void);

__attribute__((section(".isr_vector"), used))
static const uintptr_t vector_table[] = {
    (uintptr_t)&_stack_top,
    (uintptr_t)reset_handler,
    [2 ... 15] = (uintptr_t)fault_handler,
};

static void fault_handler(void)
{
    for (;;) {
    }
}

static void configure_clocks(void)
{
    // 8 MHz HSE, PLL x9, APB1 divided by two. The TIM2 clock is 72 MHz.
    RCC_CR |= BIT(16);
    while (!(RCC_CR & BIT(17))) {
    }
    FLASH_ACR = BIT(4) | 2u;
    RCC_CFGR = BIT(16) | (7u << 18) | (4u << 8) | (2u << 14);
    RCC_CR |= BIT(24);
    while (!(RCC_CR & BIT(25))) {
    }
    RCC_CFGR |= 2u;
    while ((RCC_CFGR & (3u << 2)) != (2u << 2)) {
    }
}

static void configure_peripherals(void)
{
    RCC_APB2ENR |= BIT(0) | BIT(2) | BIT(3) | BIT(14); // AFIO, GPIOA/B, USART1
    RCC_APB1ENR |= BIT(0); // TIM2

    GPIOA_CRL = (GPIOA_CRL & ~0xFu) | 0xBu; // PA0 alternate push-pull
    GPIOA_CRH = (GPIOA_CRH & ~0xFF0u) | 0x4B0u; // PA9 alternate TX, PA10 floating RX
    GPIOB_CRL = (GPIOB_CRL & ~0xFFu) | 0x22u; // PB0 and PB1 push-pull
    GPIOB_BSRR = BIT(0) | BIT(17); // PB0 high, PB1 low

    TIM2_PSC = 719u;
    TIM2_ARR = 99u;
    TIM2_CCR1 = 0;
    TIM2_CCMR1 = 6u << 4; // PWM mode 1, no compare preload
    TIM2_CCER = BIT(0);
    TIM2_EGR = BIT(0); // Load the prescaler immediately
    TIM2_CR1 = BIT(0);

    USART1_BRR = 625u; // 72 MHz / 115200 baud
    USART1_CR1 = BIT(13) | BIT(3) | BIT(2); // UE, TE, RE; 8N1 defaults
}

void reset_handler(void)
{
    configure_clocks();
    configure_peripherals();

    for (;;) {
        if (!(USART1_SR & BIT(5))) { // RXNE
            continue;
        }
        if ((uint8_t)USART1_DR == 0x55u) {
            TIM2_CCR1 = DEMO_DUTY;
            while (!(USART1_SR & BIT(7))) { // TXE
            }
            USART1_DR = DEMO_REPLY;
        }
    }
}
